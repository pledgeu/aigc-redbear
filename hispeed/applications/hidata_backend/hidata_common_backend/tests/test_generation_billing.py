from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()


from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (  # noqa: E402
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (  # noqa: E402
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (  # noqa: E402
    GenerateTaskCreateSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (  # noqa: E402
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.generation_quote import (  # noqa: E402
    GenerationQuoteReceipt,
    verify_generation_quote_token,
)


def test_quote_response_issues_token_for_exact_request(monkeypatch) -> None:
    request = GenerateTaskCreateSchema(
        model_code="test-image-model",
        task_type="text_to_image",
        prompt="生成一张测试图片",
    )
    pricing_quote = SimpleNamespace(point=14, pricing_snapshot={})

    monkeypatch.setattr(
        GenerateService,
        "_validate_active_user",
        lambda _user_id: SimpleNamespace(id=2),
    )
    monkeypatch.setattr(
        GenerateService,
        "_prepare_generation_request",
        lambda **_: (
            SimpleNamespace(code="test-image-model"),
            {},
            [],
            pricing_quote,
        ),
    )

    quote = GenerateService.quote_task(user_id=2, request=request)
    request_hash = GenerateService._build_create_request_hash(request)
    receipt = verify_generation_quote_token(
        token=quote.quote_token,
        user_id=2,
        request_hash=request_hash,
    )

    assert quote.quoted_point == 14
    assert quote.expires_at == receipt.expires_at
    assert receipt.quoted_point == 14


def test_create_uses_signed_quote_even_if_price_is_recalculated() -> None:
    issued_at = datetime.now(UTC).replace(microsecond=0)
    quote_receipt = GenerationQuoteReceipt(
        user_id=2,
        request_hash="a" * 64,
        quoted_point=10,
        issued_at=issued_at,
        expires_at=issued_at + timedelta(minutes=5),
    )
    recalculated_quote = SimpleNamespace(
        point=25,
        pricing_snapshot={"policy": {"version": 1}},
    )

    pricing_snapshot, locked_point = GenerateService._lock_pricing_quote(
        pricing_quote=recalculated_quote,
        quote_receipt=quote_receipt,
    )

    assert locked_point == 10
    assert pricing_snapshot["locked_quote"] == {
        "request_hash": "a" * 64,
        "quoted_point": 10,
        "recalculated_point_at_create": 25,
        "issued_at": issued_at.isoformat(),
        "expires_at": (issued_at + timedelta(minutes=5)).isoformat(),
    }


def test_freeze_moves_exact_quote_from_balance_to_frozen(monkeypatch) -> None:
    point_account = SimpleNamespace(balance=30, frozen_balance=0)
    created_transactions = []
    task = SimpleNamespace(
        id=1,
        user_id=2,
        task_id="GT-FREEZE",
        quoted_point=10,
    )

    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        lambda **_: None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    GenerateService._freeze_points(task)

    assert point_account.balance == 20
    assert point_account.frozen_balance == 10
    assert len(created_transactions) == 1
    assert created_transactions[0].change_amount == -10
    assert created_transactions[0].balance_after == 20


def test_settlement_refunds_unused_quote_difference(monkeypatch) -> None:
    point_account = SimpleNamespace(balance=20, frozen_balance=10)
    cost_transaction = SimpleNamespace(change_amount=-10, metadata={}, save=lambda **_: None)
    created_transactions = []
    task = SimpleNamespace(
        id=1,
        user_id=2,
        task_id="GT-PARTIAL-REFUND",
        quoted_point=10,
        pricing_snapshot={"policy": {"settlement_overage_policy": "cap_at_quote"}},
    )

    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        lambda **kw: cost_transaction if kw["transaction_type"] == "task_cost" else None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    charged_point = GenerateService._settle_points(task, calculated_point=6)

    assert charged_point == 6
    assert point_account.balance == 24
    assert point_account.frozen_balance == 0
    assert len(created_transactions) == 1
    assert created_transactions[0].transaction_type == "task_adjustment"
    assert created_transactions[0].change_amount == 4
    assert created_transactions[0].balance_after == 24


def test_failure_refund_restores_full_frozen_quote(monkeypatch) -> None:
    point_account = SimpleNamespace(balance=20, frozen_balance=10)
    cost_transaction = SimpleNamespace(change_amount=-10, metadata={}, save=lambda **_: None)
    created_transactions = []
    task = SimpleNamespace(
        id=1,
        user_id=2,
        task_id="GT-FAILURE-REFUND",
        quoted_point=10,
    )

    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )

    def get_related_transaction(**kwargs):
        if kwargs["transaction_type"] == "task_refund":
            return None
        return cost_transaction

    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        get_related_transaction,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    GenerateService._refund_points(task, description="测试失败退款")

    assert point_account.balance == 30
    assert point_account.frozen_balance == 0
    assert len(created_transactions) == 1
    assert created_transactions[0].transaction_type == "task_refund"
    assert created_transactions[0].change_amount == 10
    assert created_transactions[0].balance_after == 30
    assert cost_transaction.metadata["status"] == "refunded"


def test_settlement_never_charges_more_than_displayed_quote(monkeypatch) -> None:
    point_account = SimpleNamespace(balance=100, frozen_balance=10)
    cost_transaction = SimpleNamespace(change_amount=-10, metadata={}, save=lambda **_: None)
    created_transactions = []
    task = SimpleNamespace(
        id=1,
        user_id=2,
        task_id="GT-PRICE-GUARANTEE",
        quoted_point=10,
        pricing_snapshot={
            "policy": {
                "settlement_overage_policy": "charge_balance_if_available",
            }
        },
    )

    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        lambda **kw: cost_transaction if kw["transaction_type"] == "task_cost" else None,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    charged_point = GenerateService._settle_points(task, calculated_point=15)

    assert charged_point == 10
    assert point_account.balance == 100
    assert point_account.frozen_balance == 0
    assert created_transactions == []
    assert cost_transaction.metadata == {
        "status": "settled",
        "quoted_point": 10,
        "calculated_point": 15,
        "charged_point": 10,
        "adjustment_point": 0,
        "overage_policy": "cap_at_quote",
        "configured_overage_policy": "charge_balance_if_available",
        "applied_overage_policy": "cap_at_quote",
    }


def test_zero_quote_never_triggers_a_later_balance_charge(monkeypatch) -> None:
    task = SimpleNamespace(
        quoted_point=0,
        pricing_snapshot={
            "policy": {
                "settlement_overage_policy": "charge_balance_if_available",
            }
        },
    )

    def fail_if_account_is_loaded(_user_id):
        raise AssertionError("零积分报价不应在结算时加载账户并补扣余额")

    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        fail_if_account_is_loaded,
    )

    assert GenerateService._settle_points(task, calculated_point=8) == 0


def build_portrait_asset_task(*, status: str = "processing"):
    return SimpleNamespace(
        id=88,
        user_id=2,
        task_id="GT-PORTRAIT-ASSET-REFUND",
        status=status,
        quoted_point=10,
        input_files=[
            {
                "id": 101,
                "ark_portrait_asset_id": 501,
                "role": "reference_image",
                "file_type": "image",
                "mime_type": "image/jpeg",
                "file_ext": ".jpg",
                "file_size": 1024,
                "duration": None,
                "public_url": "asset://asset-20260831090000-volcengine",
            }
        ],
    )


def test_failed_portrait_asset_generation_refunds_without_revalidating_asset(
    monkeypatch,
) -> None:
    # This unit test exercises state/point transitions through in-memory mappers.
    # Actual PostgreSQL transaction/lock semantics belong to integration tests.
    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.service.generation_service.transaction.atomic",
        nullcontext,
    )
    point_account = SimpleNamespace(balance=20, frozen_balance=10)
    cost_transaction = SimpleNamespace(change_amount=-10, metadata={}, save=lambda **_: None)
    created_transactions = []
    task = build_portrait_asset_task()
    failed_calls = []

    monkeypatch.setattr(
        GenerationMapper,
        "mark_task_failed",
        lambda **kwargs: failed_calls.append(kwargs) or 1,
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )

    def get_related_transaction(**kwargs):
        if kwargs["transaction_type"] == "task_refund":
            return None
        return cost_transaction

    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        get_related_transaction,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    GenerateService._mark_task_failed(
        task=task,
        error_code="PROVIDER_FAILED",
        error_message="provider failed after receiving portrait asset",
    )

    assert failed_calls == [
        {
            "task_pk": 88,
            "error_code": "PROVIDER_FAILED",
            "error_message": "provider failed after receiving portrait asset",
        }
    ]
    assert point_account.balance == 30
    assert point_account.frozen_balance == 0
    assert len(created_transactions) == 1
    assert created_transactions[0].transaction_type == "task_refund"
    assert created_transactions[0].change_amount == 10
    assert task.input_files[0]["ark_portrait_asset_id"] == 501
    assert task.input_files[0]["public_url"].startswith("asset://asset-")


def test_cancel_pending_portrait_asset_generation_refunds_and_keeps_snapshot(
    monkeypatch,
) -> None:
    # This unit test exercises state/point transitions through in-memory mappers.
    # Actual PostgreSQL transaction/lock semantics belong to integration tests.
    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.service.generation_service.transaction.atomic",
        nullcontext,
    )
    point_account = SimpleNamespace(balance=5, frozen_balance=10)
    cost_transaction = SimpleNamespace(change_amount=-10, metadata={}, save=lambda **_: None)
    created_transactions = []
    task = build_portrait_asset_task(status="pending")
    cancelled_calls = []

    monkeypatch.setattr(
        GenerateService,
        "_validate_active_user",
        lambda _user_id: SimpleNamespace(id=2, status=1),
    )
    monkeypatch.setattr(
        GenerationMapper,
        "get_user_task_by_task_id",
        lambda user_id, task_id: task,
    )
    monkeypatch.setattr(
        GenerationMapper,
        "mark_task_cancelled",
        lambda **kwargs: cancelled_calls.append(kwargs) or 1,
    )
    monkeypatch.setattr(
        GenerateService,
        "_build_task_detail",
        lambda cancelled_task: SimpleNamespace(
            task_id=cancelled_task.task_id,
            status="cancelled",
            input_files=cancelled_task.input_files,
        ),
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_point_account_for_update",
        lambda _user_id: point_account,
    )
    monkeypatch.setattr(
        BillingMapper,
        "update_point_account",
        lambda _point_account: None,
    )

    def get_related_transaction(**kwargs):
        if kwargs["transaction_type"] == "task_refund":
            return None
        return cost_transaction

    monkeypatch.setattr(
        BillingMapper,
        "get_related_point_transaction",
        get_related_transaction,
    )
    monkeypatch.setattr(
        BillingMapper,
        "create_point_transaction",
        created_transactions.append,
    )

    response = GenerateService.cancel_task(
        user_id=2,
        task_id="GT-PORTRAIT-ASSET-REFUND",
    )

    assert cancelled_calls == [{"user_id": 2, "task_pk": 88}]
    assert response.status == "cancelled"
    assert response.input_files == task.input_files
    assert point_account.balance == 15
    assert point_account.frozen_balance == 0
    assert len(created_transactions) == 1
    assert created_transactions[0].transaction_type == "task_refund"
    assert task.input_files[0]["ark_portrait_asset_id"] == 501
