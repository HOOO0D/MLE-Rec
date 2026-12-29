"""Stable pytest layers for the maintained suite, independent of milestone names."""
import pytest


LAYERS = {
    "unit": "context diagnostics calibration p254 experiment_config",
    "integration": "campaign memory harness evolution p10 p11 p12 p13 p16 p17 p18 "
                   "p19_policy p19_trace p201_papers experiment_flow",
    "regression": "acceptance amazon benchmark_p7 dynamics p8 p9 p14 p15 p19_snapshot "
                  "p20_chain p20_matrix p20_rc p25_rebuild p254_build pilot scientific verification",
    "security": "llm p20_chain_window p201_budget p201_protocol p201_provider p201_harness "
                "p201_cycle experiment_security",
    "e2e": "p19_paired p201_runtime pipeline_closure torch_contract",
}
MODULE_LAYER = {"test_" + module: layer for layer, modules in LAYERS.items()
                for module in modules.split()}
OVERRIDES = {
    "test_configured_cycle": "e2e",
    "test_lock_and_budget_drift": "security",
    "test_p24_inquiry_limits": "unit",
    "test_p24_catalog_without_delivery_is_not_citable": "security",
    "test_duplicate_submission_and_operation_key": "security",
    "test_unknown_source_once_then_pause": "security",
    "test_unknown_model_pauses": "security",
    "test_protected_parent_is_never_trained": "security",
    "test_malformed_secret_yaml_never_echoed": "security",
}


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        # Explicit layer markers on new tests take precedence over the module default.
        explicit = {m.name for m in item.iter_markers() if m.name in LAYERS}
        if len(explicit) > 1:
            raise pytest.UsageError("multiple test layers: " + item.nodeid)
        if not explicit:
            layer = OVERRIDES.get(getattr(item, "originalname", None),
                                  MODULE_LAYER.get(item.path.stem, "integration"))
            item.add_marker(getattr(pytest.mark, layer))
