from .offsite_backup import status


def offsite_backup(request):
    """Off-server backup status, for the warning banner in base.html (FF-09)."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return {}
    return {"offsite_backup": status()}
