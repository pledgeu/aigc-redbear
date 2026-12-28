"""Exercise real SQL rollback in a child process with an isolated in-memory DB."""
import subprocess
import sys
import textwrap


def test_point_adjustments_and_invitations_are_audited_atomically():
    result = subprocess.run([sys.executable, '-c', textwrap.dedent('''
        from django.conf import settings
        settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
                           INSTALLED_APPS=[], USE_TZ=True, SECRET_KEY="offline-test-only")
        import django
        django.setup()
        from django.db import connection
        from unittest.mock import patch
        from starlette.requests import Request
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
        from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, PointTransaction
        from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
        from applications.hidata_backend.hidata_manage_backend.src.controller.billing_controller import admin_adjust_points
        from applications.hidata_backend.hidata_manage_backend.src.controller.users_controller import admin_invite_user
        from applications.hidata_backend.hidata_manage_backend.src.schema import PointAdjustSchema, UserInviteSchema
        from applications.hidata_backend.hidata_manage_backend.src.utils.security import AdminIdentity
        from applications.hidata_backend.hidata_manage_backend.src.service.admin_audit_service import AdminAudit
        from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import BillingMapper
        for model in [User, UserProfile, UserPointAccount, PointTransaction, OperationLog]:
            with connection.schema_editor() as editor:
                editor.create_model(model)
        actor = User.objects.create(account="hms_cjk", username="原昵称", role="admin", password_hash="unused")
        user = User.objects.create(account="customer", password_hash="unused")
        UserPointAccount.objects.create(user=user, balance=50, frozen_balance=0)
        admin = AdminIdentity(actor.id, actor.account, actor.username, actor.role)
        request = Request({"type": "http", "method": "POST", "path": "/api/admin/billing/point-transactions/adjust",
                           "headers": [(b"user-agent", b"audit-test")], "client": ("192.0.2.3", 1234)})
        body = PointAdjustSchema(account=user.account, change_amount=100, reason="补偿")
        with patch.object(BillingMapper, "get_point_account", side_effect=lambda uid: UserPointAccount.objects.get(user_id=uid)), patch("applications.hidata_backend.hidata_common_backend.src.service.membership_points_service.sync_account", side_effect=lambda account: account):
            # Repeat grants by the same actor must not collide with business uniqueness.
            for _ in range(2):
                admin_adjust_points.__wrapped__(body, request, admin)
            assert UserPointAccount.objects.get(user=user).balance == 250
            assert PointTransaction.objects.count() == 2
            assert OperationLog.objects.count() == 2
            txn = PointTransaction.objects.latest("id")
            audit = OperationLog.objects.latest("id")
            assert txn.metadata["operator"]["account"] == "hms_cjk"
            assert audit.resource_id == str(txn.id)
            assert audit.metadata["balance_before"] == 150
            assert audit.metadata["balance_after"] == 250
            assert audit.ip_address == "192.0.2.3"
            assert audit.user_agent == "audit-test"
            actor.username = "新昵称"
            actor.save()
            assert txn.metadata["operator"]["username"] == "原昵称"
            with patch.object(AdminAudit, "record", side_effect=RuntimeError("audit unavailable")):
                try:
                    admin_adjust_points.__wrapped__(body, request, admin)
                    raise AssertionError("Expected audit failure")
                except RuntimeError:
                    pass
            assert UserPointAccount.objects.get(user=user).balance == 250
            assert PointTransaction.objects.count() == 2
            negative = PointAdjustSchema(account=user.account, change_amount=-300, reason="余额不足")
            from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
            try:
                admin_adjust_points.__wrapped__(negative, request, admin)
                raise AssertionError("Expected insufficient balance")
            except BusinessException:
                pass
            assert PointTransaction.objects.count() == 2
        with patch("applications.hidata_backend.hidata_manage_backend.src.service.user_service.generate_password_hash", return_value="offline-hash"):
            invite = UserInviteSchema(account="invited", temporary_password="offline-password", initial_points=75)
            admin_invite_user.__wrapped__(invite, request, admin)
            grant = PointTransaction.objects.get(transaction_type="admin_grant")
            assert grant.metadata["operator"]["account"] == "hms_cjk"
            assert grant.change_amount == 75
            with patch.object(AdminAudit, "record", side_effect=RuntimeError("audit unavailable")):
                try:
                    admin_invite_user.__wrapped__(UserInviteSchema(account="rolled-back", temporary_password="offline-password", initial_points=75), request, admin)
                    raise AssertionError("Expected audit failure")
                except RuntimeError:
                    pass
            assert not User.objects.filter(account="rolled-back").exists()
            assert PointTransaction.objects.count() == 3
    ''')], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
