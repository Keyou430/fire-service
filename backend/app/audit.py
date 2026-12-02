from .models import Audit


def record(db, identity, action, target):
    db.add(Audit(organization=identity.organization, actor=identity.subject, action=action, target=target))
