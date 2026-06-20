from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_runtime_modules_are_not_grouped_under_a_trainer_package():
    trainer_dir = PROJECT_ROOT / "src" / "trainer"

    assert list(trainer_dir.glob("*.py")) == []
    assert (PROJECT_ROOT / "src" / "inference" / "prelabel_dispatcher.py").exists()
    assert (PROJECT_ROOT / "src" / "inference" / "active_evaluator.py").exists()
    assert not (PROJECT_ROOT / "src" / "inference" / "quantizer.py").exists()
    assert (PROJECT_ROOT / "src" / "integration" / "dataset_readiness.py").exists()
    assert (PROJECT_ROOT / "src" / "integration" / "dataset_version_binding.py").exists()
    assert (PROJECT_ROOT / "src" / "runtime" / "celery_app.py").exists()


def test_production_runtime_does_not_ship_training_dispatcher_or_celery_task():
    legacy_trainer_dir = PROJECT_ROOT / "src" / "trainer"
    celery_source = (PROJECT_ROOT / "src" / "runtime" / "celery_app.py").read_text(
        encoding="utf-8"
    )

    assert not (legacy_trainer_dir / "task_dispatcher.py").exists()
    assert not (legacy_trainer_dir / "finetune_service.py").exists()
    assert not (legacy_trainer_dir / "fine_tuner.py").exists()
    assert not (legacy_trainer_dir / "detection_tuner.py").exists()
    assert not (legacy_trainer_dir / "head_remapper.py").exists()
    assert not (legacy_trainer_dir / "data_augmenter.py").exists()
    assert (PROJECT_ROOT / "src" / "processor" / "data_augmenter.py").exists()
    assert "run_celery_finetune_task" not in celery_source
    assert 'name="tasks.run_celery_finetune_task"' not in celery_source
    assert "ClassificationFineTuner" not in celery_source
    assert "DetectionFineTuner" not in celery_source
    assert "write_training_status" not in celery_source
    assert "read_training_status" not in celery_source
    assert "current_training_task_id" not in celery_source
    assert "training_status" not in celery_source


def test_api_uses_model_asset_service_instead_of_finetune_service():
    route_source = (PROJECT_ROOT / "src" / "api" / "routes" / "inference.py").read_text(
        encoding="utf-8"
    )
    route_registry = (PROJECT_ROOT / "src" / "api" / "routes" / "__init__.py").read_text(
        encoding="utf-8"
    )

    assert "from src.inference.model_asset_service import ModelAssetService" in route_source
    assert "FinetuneService" not in route_source
    assert "src.trainer.finetune_service" not in route_source
    assert not (PROJECT_ROOT / "src" / "api" / "routes" / "finetune.py").exists()
    assert "finetune" not in route_registry.lower()
    assert "/finetune" not in route_source


def test_openapi_metadata_describes_training_preparation_not_finetuning():
    main_source = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
    config_source = (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")

    assert "server.openapi.title" in main_source
    assert "server.openapi.description" in main_source
    assert "server.openapi.version" in main_source
    assert "fine-tuning workflows" not in main_source
    assert "finetune" not in main_source.lower()
    assert "training preparation" in config_source
    assert "fine-tuning workflows" not in config_source
    assert "finetune" not in config_source.lower()


def test_model_roles_and_configuration_do_not_expose_finetune_base_models():
    role_source = (PROJECT_ROOT / "src" / "config" / "model_roles.py").read_text(encoding="utf-8")
    config_source = (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")

    assert "FINE_TUNE_BASE_ROLE_BY_TASK" not in role_source
    assert "get_finetune_base_model_role" not in role_source
    assert "resolve_finetune_model_defaults" not in role_source
    assert '"fine_tuning"' not in role_source
    assert "classification_finetune_base" not in config_source
    assert "detection_finetune_base" not in config_source
    assert "segmentation_finetune_base" not in config_source
    assert not (PROJECT_ROOT / "frontend" / "src" / "config" / "modelTrainingPresets.js").exists()


def test_configuration_and_task_registry_do_not_define_training_runtime_options():
    config_source = (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")
    task_source = (PROJECT_ROOT / "src" / "config" / "annotation_tasks.py").read_text(
        encoding="utf-8"
    )
    healer_source = (PROJECT_ROOT / "src" / "checker" / "healer.py").read_text(
        encoding="utf-8"
    )
    cleanup_source = (PROJECT_ROOT / "src" / "processor" / "cleanup_worker.py").read_text(
        encoding="utf-8"
    )

    assert "\ntraining:" not in config_source
    assert "src.trainer" not in config_source
    assert "temp_yolo_train_dir" not in config_source
    assert "finetune_trainer_mode" not in task_source
    assert "get_finetune_task_keys" not in task_source
    assert "get_finetune_trainer_mode" not in task_source
    assert "heal_expired_model_archives" not in healer_source
    assert "expired_training_run" not in cleanup_source
    assert "/api/finetune" not in config_source


def test_model_operations_outside_data_preparation_are_not_shipped():
    api_source = (PROJECT_ROOT / "frontend" / "src" / "services" / "api.js").read_text(
        encoding="utf-8"
    )
    model_service_source = (
        PROJECT_ROOT / "src" / "inference" / "model_asset_service.py"
    ).read_text(encoding="utf-8")

    assert "quantizeModel" not in api_source
    assert "hotSwapModel" not in api_source
    assert "hot_swap_adapter" not in model_service_source
    assert not (
        PROJECT_ROOT / "frontend" / "src" / "components" / "QuantizationDiagnosticsHUD.jsx"
    ).exists()
    assert not (
        PROJECT_ROOT / "frontend" / "src" / "components" / "LoRAHeadSwapHUD.jsx"
    ).exists()
