from types import SimpleNamespace

from applications.hidata_aiend.src.service.operational_health import readiness_report


class Registry:
    def resolve(self, modality, model):
        if modality != "text" or model != "huoshanfangzhou/seed":
            raise ValueError("not registered")
        return SimpleNamespace(model_env="MODEL_ID")


def test_readiness_never_exposes_model_id_or_key():
    report = readiness_report(Registry(), "text:huoshanfangzhou/seed", lambda key: "private-value")
    assert report["status"] == "ready"
    assert "private-value" not in str(report)
    assert report["provider_connectivity_checked"] is False


def test_readiness_reports_missing_invalid_and_ambiguous_models():
    report = readiness_report(Registry(), "text:huoshanfangzhou/seed,text:unknown,missing-modality", lambda key: "")
    assert report["status"] == "not_ready"
    assert len(report["unavailable_models"]) == 3


def test_optional_provider_not_configured_does_not_block_unrelated_service():
    assert readiness_report(Registry(), "", lambda key: None)["status"] == "ready"
