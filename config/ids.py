from django.db import IntegrityError, transaction


def lowest_free_id(model):
    """The smallest positive id not used by `model` yet (fills the gaps left by deleted rows)."""
    expected = 1
    for pk in model._default_manager.order_by('pk').values_list('pk', flat=True).iterator():
        if pk != expected:
            break
        expected += 1
    return expected


class ReuseFreeIdMixin:
    """New rows take the lowest unused id instead of always counting up, so a deleted id is reused.

    Existing rows never change id, so links, QR codes and receipts that already exist stay valid.
    """

    def save(self, *args, **kwargs):
        if not (self._state.adding and self.pk is None):
            return super().save(*args, **kwargs)
        model = type(self)
        for attempt in range(3):                         # retry if two requests grab the same free id
            self.pk = lowest_free_id(model)
            if not args:
                kwargs.setdefault('force_insert', True)
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                if attempt == 2:
                    self.pk = None
                    raise
        return None