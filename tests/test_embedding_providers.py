from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.memory.providers import (ChromaDefaultEmbeddingProvider, EmbeddingProviderError,
                                  embedding_provider_from_environment)


class EmbeddingProviderTests(unittest.TestCase):
    def test_local_provider_normalizes_vectors_to_plain_floats(self):
        provider = ChromaDefaultEmbeddingProvider(lambda texts: [[1, 2.5] for _ in texts])
        self.assertEqual(provider.embed(["one", "two"]), [[1.0, 2.5], [1.0, 2.5]])

    def test_local_provider_rejects_inconsistent_dimensions(self):
        provider = ChromaDefaultEmbeddingProvider(lambda texts: [[1.0], [1.0, 2.0]])
        with self.assertRaises(EmbeddingProviderError):
            provider.embed(["one", "two"])

    def test_missing_remote_settings_select_local_chroma_provider(self):
        names = {"EMBEDDING_BASE_URL": "", "EMBEDDING_MODEL": "", "EMBEDDING_API_KEY": ""}
        with patch.dict(os.environ, names):
            with patch("app.memory.providers.ChromaDefaultEmbeddingProvider") as fallback:
                provider = embedding_provider_from_environment()
        fallback.assert_called_once_with()
        self.assertIs(provider, fallback.return_value)

    def test_partial_remote_settings_fail_validation(self):
        values = {"EMBEDDING_BASE_URL": "https://example.invalid/v1",
                  "EMBEDDING_MODEL": "", "EMBEDDING_API_KEY": ""}
        with patch.dict(os.environ, values):
            with self.assertRaisesRegex(ValueError, "together"):
                embedding_provider_from_environment()


if __name__ == "__main__":
    unittest.main()
