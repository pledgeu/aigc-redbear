from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.ark_assets_model import (  # noqa: E402
    ArkAssetGroup,
    ArkPortraitAsset,
    ArkPortraitAssetGrant,
    ArkProviderAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import (  # noqa: E402
    File,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (  # noqa: E402
    User,
)


def test_existing_ark_tables_are_unmanaged() -> None:
    models = (
        ArkProviderAccount,
        ArkAssetGroup,
        ArkPortraitAsset,
        ArkPortraitAssetGrant,
    )

    assert all(model._meta.managed is False for model in models)


def test_existing_ark_table_names_are_mapped_exactly() -> None:
    assert ArkProviderAccount._meta.db_table == "ark_provider_accounts"
    assert ArkAssetGroup._meta.db_table == "ark_asset_groups"
    assert ArkPortraitAsset._meta.db_table == "ark_portrait_assets"
    assert ArkPortraitAssetGrant._meta.db_table == "ark_portrait_asset_grants"


def test_portrait_asset_foreign_key_columns_match_existing_sql() -> None:
    expected_columns = {
        "provider_account": "provider_account_id",
        "group_record": "group_record_id",
        "owner_user": "owner_user_id",
        "source_file": "source_file_id",
    }

    actual_columns = {
        field_name: ArkPortraitAsset._meta.get_field(field_name).column
        for field_name in expected_columns
    }

    assert actual_columns == expected_columns


def test_portrait_asset_user_and_file_relations_are_resolved() -> None:
    assert ArkPortraitAsset._meta.get_field("owner_user").remote_field.model is User
    assert ArkPortraitAsset._meta.get_field("source_file").remote_field.model is File


def test_portrait_asset_choices_match_database_constraints() -> None:
    assert set(ArkPortraitAsset.PortraitKind.values) == {"virtual", "real"}
    assert set(ArkPortraitAsset.AssetType.values) == {"Image", "Video", "Audio"}
    assert set(ArkPortraitAsset.Visibility.values) == {
        "private",
        "shared",
        "system",
    }
    assert set(ArkPortraitAsset.Status.values) == {
        "PENDING",
        "UPLOADING",
        "PROCESSING",
        "ACTIVE",
        "FAILED",
        "DELETING",
        "DELETED",
    }
