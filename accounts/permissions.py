def can_change_privileges(actor, target):
    """Role/status changes: never on yourself; admin accounts only by a superuser."""
    if actor.pk == target.pk:
        return False
    if target.is_superuser or target.is_admin_role:
        return actor.is_superuser
    return actor.is_admin_role