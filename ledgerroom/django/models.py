from ledgerroom.django.indexes import ScheduledIndex
from django.db import models
from ledgerroom import Event


class Record(models.Model):
    tenant = models.CharField(max_length=128)
    stream = models.CharField(max_length=128)
    revision = models.PositiveBigIntegerField()
    event_id = models.CharField(max_length=128)
    kind = models.CharField(max_length=128)
    body = models.TextField()
    envelope_schema = models.PositiveSmallIntegerField(default=1)

    class Meta:
        unique_together = (("tenant", "stream", "revision"), ("tenant", "event_id"))

    def event(self):
        if self.envelope_schema != 1:
            raise ValueError("Unsupported stored event envelope")
        return Event(
            self.tenant, self.stream, self.revision, self.event_id, self.kind, self.body
        )


class Job(models.Model):
    class Meta:
        abstract = True
        indexes = [
            ScheduledIndex(
                fields=["available_at"],
                name="lr_%(class)s_scheduled",
            )
        ]

    lease = models.UUIDField(null=True)
    available_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    dead_at = models.DateTimeField(null=True)

    last_failure_at = models.DateTimeField(null=True)
    record = models.OneToOneField(Record, on_delete=models.PROTECT, primary_key=True)


class Pending(Job):
    archive_failures = models.PositiveIntegerField(default=0)
    archive_only = models.BooleanField(default=False)


class SendPending(Job):
    pass


class ArchiveReceipt(models.Model):
    record = models.OneToOneField(Record, on_delete=models.PROTECT, primary_key=True)
    bucket = models.TextField()
    key = models.TextField()
    version = models.TextField()
    retain_until = models.DateTimeField()


class DestinationPause(models.Model):
    destination = models.CharField(max_length=16, primary_key=True)
    until = models.DateTimeField()
    consecutive = models.PositiveIntegerField(default=1)


class OutboxMode(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    dual = models.BooleanField()


class ProjectionState(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    revision = models.PositiveBigIntegerField()
    anchor = models.CharField(max_length=64)
    body = models.TextField()
