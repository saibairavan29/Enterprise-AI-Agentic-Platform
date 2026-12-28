import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock
import numpy as np

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework import status

from enterprise_platform.db_config import (
    build_initial_database_config,
    verify_or_fallback_database_at_startup,
)
from knowledge_assistant.rag_service import _NumpyFlatIPIndex


class HealthCheckTests(APITestCase):
    """Test suite for the database-aware health check endpoint."""

    def setUp(self):
        self.health_url = reverse('health_check')

    def test_health_check_endpoint(self):
        response = self.client.get(self.health_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])

        data = response.data['data']
        self.assertIn('application', data)
        self.assertEqual(data['status'], 'healthy')
        self.assertEqual(data['version'], '1.0.0')
        self.assertEqual(data['database_connection'], 'healthy')
        self.assertIn('database', data)
        self.assertIn(data['database']['engine'], ('postgresql', 'sqlite3'))
        self.assertIn('fallback_active', data['database'])
        self.assertIn('timestamp', response.data)
        self.assertIn('environment', data)


class DatabaseConfigFallbackTests(SimpleTestCase):
    """Tests for PostgreSQL-primary selection and controlled SQLite fallback."""

    def test_initial_config_prefers_postgresql_without_connecting(self):
        with patch.dict(os.environ, {'DB_ENGINE': 'postgresql', 'DB_NAME': 'enterprise_db'}, clear=False):
            dbs, state = build_initial_database_config(Path(settings.BASE_DIR))
            self.assertEqual(dbs['default']['ENGINE'], 'django.db.backends.postgresql')
            self.assertEqual(state['PRIMARY_DB_ENGINE'], 'postgresql')
            self.assertFalse(state['DB_INITIALIZED'])

    @patch('psycopg2.connect')
    def test_scenario_a_postgresql_available(self, mock_connect):
        mock_conn = MagicMock()
        mock_connect.return_value = mock_conn
        pg_dbs = {
            'default': {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': 'enterprise_db',
                'USER': 'postgres',
                'PASSWORD': 'secret_value',
                'HOST': 'localhost',
                'PORT': '5432',
            }
        }
        with override_settings(DATABASES=pg_dbs, ALLOW_SQLITE_FALLBACK=True, DB_INITIALIZED=False):
            verify_or_fallback_database_at_startup(force=True)
            self.assertFalse(settings.DB_FALLBACK_ACTIVE)
            self.assertIsNone(settings.DB_DIAGNOSTIC_ERROR)
            self.assertEqual(settings.DATABASES['default']['ENGINE'], 'django.db.backends.postgresql')
            mock_conn.close.assert_called_once()

    @patch('psycopg2.connect', side_effect=Exception('connection refused'))
    def test_scenario_b_postgresql_unavailable_fallback_enabled(self, _mock_connect):
        with tempfile.NamedTemporaryFile(suffix='.sqlite3', delete=False) as tmp:
            tmp_path = tmp.name
        try:
            pg_dbs = {
                'default': {
                    'ENGINE': 'django.db.backends.postgresql',
                    'NAME': 'enterprise_db',
                    'USER': 'postgres',
                    'PASSWORD': 'secret_value',
                    'HOST': 'localhost',
                    'PORT': '5432',
                }
            }
            fake_connections = MagicMock()
            fake_connections.configure_settings.return_value = {
                'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': tmp_path}
            }
            with patch('django.db.connections', fake_connections), override_settings(
                DATABASES=pg_dbs,
                ALLOW_SQLITE_FALLBACK=True,
                SQLITE_DB_PATH=tmp_path,
                DB_INITIALIZED=False,
            ):
                verify_or_fallback_database_at_startup(force=True)
                self.assertTrue(settings.DB_FALLBACK_ACTIVE)
                self.assertIn('connection refused', settings.DB_DIAGNOSTIC_ERROR)
                self.assertNotIn('secret_value', settings.DB_DIAGNOSTIC_ERROR)
                self.assertEqual(settings.DATABASES['default']['ENGINE'], 'django.db.backends.sqlite3')
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    @patch('psycopg2.connect', side_effect=Exception('authentication failed'))
    def test_scenario_c_postgresql_unavailable_fallback_disabled_raises(self, _mock_connect):
        pg_dbs = {
            'default': {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': 'enterprise_db',
                'USER': 'postgres',
                'PASSWORD': 'secret_value',
                'HOST': 'localhost',
                'PORT': '5432',
            }
        }
        with override_settings(DATABASES=pg_dbs, ALLOW_SQLITE_FALLBACK=False, DB_INITIALIZED=False):
            with self.assertRaises(ImproperlyConfigured) as ctx:
                verify_or_fallback_database_at_startup(force=True)
            self.assertNotIn('secret_value', str(ctx.exception))


class NumpyFlatIPIndexTests(SimpleTestCase):
    """Tests verifying _NumpyFlatIPIndex parity with FAISS IndexFlatIP semantics."""

    def test_empty_index_and_invalid_dimensions(self):
        idx = _NumpyFlatIPIndex(384)
        q = np.ones((1, 384), dtype='float32')
        scores, ids = idx.search(q, 5)
        self.assertEqual(scores.shape, (1, 0))
        self.assertEqual(ids.shape, (1, 0))

        with self.assertRaises(ValueError):
            idx.add(np.ones((2, 128), dtype='float32'))
        with self.assertRaises(ValueError):
            idx.search(np.ones((1, 128), dtype='float32'), 3)

    def test_normalized_inner_product_ranking_and_ties(self):
        idx = _NumpyFlatIPIndex(4)
        vecs = np.array([
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],  # tie with index 0
            [0.6, 0.8, 0.0, 0.0],
        ], dtype='float32')
        idx.add(vecs)
        q = np.array([[1.0, 0.0, 0.0, 0.0]], dtype='float32')
        scores, ids = idx.search(q, 3)
        self.assertEqual(list(ids[0]), [0, 2, 3])
        self.assertAlmostEqual(float(scores[0][0]), 1.0, places=5)
        self.assertAlmostEqual(float(scores[0][2]), 0.6, places=5)

    def test_persistence_save_and_reload(self):
        idx = _NumpyFlatIPIndex(4)
        vecs = np.eye(4, dtype='float32')
        idx.add(vecs)
        with tempfile.NamedTemporaryFile(suffix='.npz', delete=False) as tmp:
            path = tmp.name
        try:
            idx.save(path)
            loaded = _NumpyFlatIPIndex.load(path)
            self.assertEqual(loaded.ntotal, 4)
            scores, ids = loaded.search(np.array([[0.0, 0.0, 1.0, 0.0]], dtype='float32'), 1)
            self.assertEqual(int(ids[0][0]), 2)
            self.assertAlmostEqual(float(scores[0][0]), 1.0, places=5)
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def test_large_index_memory_and_search(self):
        rng = np.random.default_rng(42)
        vecs = rng.normal(size=(5000, 384)).astype('float32')
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        vecs /= norms
        idx = _NumpyFlatIPIndex(384)
        idx.add(vecs)
        self.assertEqual(idx.ntotal, 5000)
        scores, ids = idx.search(vecs[123:124], 5)
        self.assertEqual(int(ids[0][0]), 123)
        self.assertAlmostEqual(float(scores[0][0]), 1.0, places=4)


class DeviceUtilsTests(SimpleTestCase):
    """Tests for device_utils SentenceTransformer cache, CUDA fallback, and OOM retry."""

    def setUp(self):
        from common import device_utils
        with device_utils._MODEL_CACHE_LOCK:
            device_utils._SHARED_ST_MODELS.clear()

    def tearDown(self):
        from common import device_utils
        with device_utils._MODEL_CACHE_LOCK:
            device_utils._SHARED_ST_MODELS.clear()

    def test_force_cpu_and_cache_key_isolation(self):
        from common import device_utils

        fake_cuda = MagicMock()
        fake_cuda.device = 'cuda:0'
        fake_cpu = MagicMock()
        fake_cpu.device = 'cpu'

        with patch('common.device_utils.resolve_embedding_device', side_effect=[
            ('cuda', {'cuda_available': True, 'selected_device': 'cuda', 'gpu_name': 'RTX 4050', 'fallback_reason': None}),
            ('cpu', {'cuda_available': False, 'selected_device': 'cpu', 'gpu_name': None, 'fallback_reason': 'force_cpu=True requested by caller'}),
        ]), patch('common.device_utils._load_st_with_local_cache', side_effect=[fake_cuda, fake_cpu]):
            m_cuda, meta_cuda = device_utils.get_shared_sentence_transformer('test-model', force_cpu=False)
            m_cpu, meta_cpu = device_utils.get_shared_sentence_transformer('test-model', force_cpu=True)

        self.assertIs(m_cuda, fake_cuda)
        self.assertEqual(meta_cuda['actual_device'], 'cuda:0')
        self.assertIs(m_cpu, fake_cpu)
        self.assertEqual(meta_cpu['actual_device'], 'cpu')

        # Subsequent call with force_cpu=False still returns cached CUDA model
        m_cuda_again, _ = device_utils.get_shared_sentence_transformer('test-model', force_cpu=False)
        self.assertIs(m_cuda_again, fake_cuda)

    def test_cuda_load_failure_falls_back_explicitly_to_cpu(self):
        from common import device_utils

        fake_cpu = MagicMock()
        fake_cpu.device = 'cpu'

        def fake_loader(_name, device):
            if device == 'cuda':
                raise RuntimeError('CUDA driver error')
            return fake_cpu

        with patch('common.device_utils.resolve_embedding_device', return_value=(
            'cuda', {'cuda_available': True, 'selected_device': 'cuda', 'gpu_name': 'RTX 4050', 'fallback_reason': None}
        )), patch('common.device_utils._load_st_with_local_cache', side_effect=fake_loader):
            model, meta = device_utils.get_shared_sentence_transformer('test-model', force_cpu=False)

        self.assertIs(model, fake_cpu)
        self.assertEqual(meta['selected_device'], 'cpu')
        self.assertEqual(meta['actual_device'], 'cpu')
        self.assertIn('CUDA load failed', meta['fallback_reason'])

    def test_encode_oom_retries_smaller_batch_and_falls_back_to_cpu(self):
        from common import device_utils

        fake_model = MagicMock()
        fake_model.device = 'cuda:0'

        # First call OOMs, second call (batch_size=8) OOMs, third call (after .to('cpu')) succeeds
        fake_model.encode.side_effect = [
            RuntimeError('CUDA out of memory'),
            RuntimeError('CUDA out of memory on retry'),
            np.ones((2, 4), dtype='float32'),
        ]
        with device_utils._MODEL_CACHE_LOCK:
            device_utils._SHARED_ST_MODELS[('test-model', False)] = (
                fake_model,
                {'selected_device': 'cuda', 'actual_device': 'cuda:0', 'fallback_reason': None},
            )

        with patch('torch.cuda.empty_cache', create=True):
            out = device_utils.encode_in_bounded_batches(fake_model, ['a', 'b'], batch_size=32)

        self.assertEqual(out.shape, (2, 4))
        fake_model.to.assert_called_once_with('cpu')
        _, cached_meta = device_utils._SHARED_ST_MODELS[('test-model', False)]
        self.assertEqual(cached_meta['selected_device'], 'cpu')
        self.assertEqual(cached_meta['actual_device'], 'cpu')
        self.assertIn('CUDA OOM fallback to CPU', cached_meta['fallback_reason'])
