"""Backend-specific index DDL used by migration 0010."""

from django.db import models


class ScheduledIndex(models.Index):
    """Only index scheduled rows where supported, otherwise keep the full index."""

    def create_sql(self, model, schema_editor, using="", **kwargs):
        if schema_editor.connection.features.supports_partial_indexes:
            partial = models.Index(
                fields=self.fields,
                name=self.name,
                condition=models.Q(available_at__isnull=False),
            )
            return partial.create_sql(model, schema_editor, using=using, **kwargs)
        return super().create_sql(model, schema_editor, using=using, **kwargs)
