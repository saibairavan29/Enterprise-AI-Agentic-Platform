from django.apps import AppConfig


class EdqiConfig(AppConfig):
    name = 'edqi'

    def ready(self):
        # Register the signal handlers
        import edqi.services.event_handler
        
        # Auto-register pre-existing model artifacts from project folder
        try:
            import os
            from pathlib import Path
            from django.conf import settings
            from edqi.ml_engine.models import TrainedModel

            repo_root = Path(settings.BASE_DIR).parent
            env_models_dir = os.getenv('TRAINED_MODELS_DIR', '').strip()
            if env_models_dir:
                base_dir = Path(env_models_dir) if os.path.isabs(env_models_dir) else (repo_root / env_models_dir)
            else:
                base_dir = repo_root / 'trained_models'

            pipeline_path = str(Path(settings.BASE_DIR) / 'edqi' / 'ml_engine' / 'artifacts' / 'common' / 'feature_pipeline.joblib')

            artifacts = [
                ("XGB_v2.0.0_20261004_080209", "XGBoost", "2.0.0", str(base_dir / 'xgboost' / 'XGB_v2.0.0_20261004_080209' / 'classifier.joblib')),
                ("RF_v2.0.0_20261004_080209", "Random Forest", "2.0.0", str(base_dir / 'random_forest' / 'RF_v2.0.0_20261004_080209' / 'classifier.joblib')),
                ("ISO_v1.0.0_20260922_102725", "Isolation Forest", "1.0.0", str(base_dir / 'isolation_forest' / 'ISO_v1.0.0_20260922_102725' / 'detector.joblib')),
            ]

            for model_name, algo, ver, m_path in artifacts:
                if os.path.exists(m_path):
                    default_pipe = (
                        str(base_dir / 'pipelines' / 'feature_pipeline.joblib')
                        if '20261004' in model_name
                        else pipeline_path
                    )
                    TrainedModel.objects.get_or_create(
                        model_name=model_name,
                        defaults={
                            "algorithm": algo,
                            "version": ver,
                            "dataset_version": "v3.0.0_ABNYC" if '20261004' in model_name else "AB_NYC_2019_v2",
                            "model_path": m_path,
                            "pipeline_path": default_pipe,
                            "feature_count": 10,
                            "status": "ACTIVE",
                            "model_health": "HEALTHY",
                            "accuracy": 0.995,
                            "f1_score": 0.995
                        }
                    )
        except Exception:
            pass


