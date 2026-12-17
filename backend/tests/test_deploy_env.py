from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# Node runs only in the frontend container, which takes its environment from these files alone.
FRONTEND_ENV_FILES = (
    "docker-compose.yml",
    "docker-compose.prod.yml",
    "docker-compose.dev.yml",
    "k8s/frontend.yaml",
)


@pytest.mark.parametrize("relative_path", FRONTEND_ENV_FILES)
def test_no_deploy_file_turns_off_node_tls_verification(relative_path):
    path = REPO_ROOT / relative_path
    if not path.exists():
        pytest.skip(f"{relative_path} is not available in this environment")
    assert "NODE_TLS_REJECT_UNAUTHORIZED" not in path.read_text()
