from django.db import models


class Stock(models.Model):
    workspace = models.CharField(max_length=64)
    receiver = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=0)
