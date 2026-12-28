from django.test import TransactionTestCase
from django.contrib.auth import get_user_model
from ledgerroom.django.models import Record
from .demo import seed


class Viewer(TransactionTestCase):
    url = "/admin/ledgerroom/record/"

    def setUp(self):
        seed("example")
        self.first, self.last = Record.objects.order_by("revision")
        self.detail = f"{self.url}{self.first.pk}/change/"
        self.client.force_login(get_user_model().objects.get(username="operator"))

    def test_history(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Archive failures: 1")
        self.assertContains(page, "Pending")
        self.assertNotContains(page, "simulated archive outage")
        for row, balance in [(self.first, 4), (self.last, 7)]:
            detail = self.client.get(f"{self.url}{row.pk}/change/")
            self.assertContains(detail, "Stock at revision")
            self.assertRegex(detail.content.decode(), rf">\s*{balance}\s*<")
            self.assertNotContains(detail, "alice")

    def test_permissions(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.detail).status_code, 302)
        user = get_user_model().objects.create_user("staff", is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(self.detail).status_code, 302)

    def test_readonly(self):
        for url in (
            self.url + "add/",
            self.detail,
            f"{self.url}{self.first.pk}/delete/",
        ):
            self.assertIn(self.client.post(url, {"body": "{}"}).status_code, (403, 405))
        self.assertEqual(Record.objects.count(), 2)
        self.first.refresh_from_db()
        self.assertNotEqual(self.first.body, "{}")

    def test_mixed_history(self):
        Record.objects.filter(pk=self.first.pk).update(
            kind="stock.received.v1", body='{"quantity":4,"receiver":"alice"}'
        )
        self.assertContains(self.client.get(self.detail), "stock.received.v1")
        page = self.client.get(f"{self.url}{self.last.pk}/change/")
        self.assertContains(page, "stock.received.v2")
        self.assertRegex(page.content.decode(), r">\s*7\s*<")
