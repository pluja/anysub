import pytest
from fakes import FakeAdapter

from anysub_worker.adapter import Adapter, TranscriptionAdapter
from anysub_worker.adapters.madlad import adapter as madlad_adapter
from anysub_worker.adapters.whispercpp import adapter as whispercpp_adapter
from anysub_worker.models import (
    REMOTE_ADAPTER_ID,
    AdapterCapability,
    AdapterManifest,
    AdapterModel,
)
from anysub_worker.registry import AdapterLoadError, AdapterRegistry


def test_registry_resolves_adapter_by_capability() -> None:
    registry = AdapterRegistry((FakeAdapter(),))

    adapter = registry.require("builtin.fake", "fake-v1", AdapterCapability.TRANSCRIBE)

    assert adapter.manifest.display_name == "Deterministic test adapter"


def test_discovery_registers_only_production_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(madlad_adapter, "find_spec", lambda name: object())
    monkeypatch.setattr(whispercpp_adapter.shutil, "which", lambda program: f"/bin/{program}")

    assert [adapter.manifest.id for adapter in AdapterRegistry.discover().adapters] == [
        "madlad",
        "whispercpp",
    ]


def test_discovery_skips_adapters_without_their_programs_and_libraries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(madlad_adapter, "find_spec", lambda name: None)
    monkeypatch.setattr(whispercpp_adapter.shutil, "which", lambda program: None)

    assert AdapterRegistry.discover().adapters == ()


def test_registry_reserves_the_remote_adapter_id() -> None:
    class RemoteImpostor(FakeAdapter):
        @property
        def manifest(self) -> AdapterManifest:
            return super().manifest.model_copy(update={"id": REMOTE_ADAPTER_ID})

    with pytest.raises(AdapterLoadError, match="reserved"):
        AdapterRegistry((RemoteImpostor(),))


def test_base_protocol_does_not_require_unrelated_capabilities() -> None:
    class ManifestOnlyAdapter:
        @property
        def manifest(self) -> AdapterManifest:
            return AdapterManifest(
                id="test.align-only",
                displayName="Alignment only",
                version="1.0.0",
                models=(
                    AdapterModel(
                        id="test-model",
                        displayName="Test model",
                        capabilities=(AdapterCapability.ALIGN,),
                    ),
                ),
            )

    adapter = ManifestOnlyAdapter()

    assert isinstance(adapter, Adapter)
    assert not isinstance(adapter, TranscriptionAdapter)
    assert AdapterRegistry((adapter,)).adapters == (adapter,)
