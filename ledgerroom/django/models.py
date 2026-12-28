from django.db import models
from ledgerroom import Event


class Record(models.Model):
    tenant = models.CharField(max_length=128)
    stream = models.CharField(max_length=128)
    revision = models.PositiveBigIntegerField()
    event_id = models.CharField(max_length=128)
    kind = models.CharField(max_length=128)
    body = models.TextField()

    class Meta:
        unique_together = (("tenant", "stream", "revision"), ("tenant", "event_id"))

    def event(self):
        return Event(
            self.tenant, self.stream, self.revision, self.event_id, self.kind, self.body
        )


class Pending(models.Model):
    archive_failures = models.PositiveIntegerField(default=0)
    last_failure_at = models.DateTimeField(null=True)
    record = models.OneToOneField(Record, on_delete=models.PROTECT, primary_key=True)


class ArchiveReceipt(models.Model):
    record = models.OneToOneField(Record, on_delete=models.PROTECT, primary_key=True)
    bucket = models.TextField()
    key = models.TextField()
    version = models.TextField()
    retain_until = models.DateTimeField()
