from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # 基础设施
    database_url: str = "postgresql+asyncpg://lingshu:lingshu_dev_pwd@localhost:5432/lingshu_hub"
    redis_url: str = "redis://localhost:6380/0"

    # 安全
    jwt_secret_key: str = "lingshu_dev_jwt_secret_key_change_me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720
    credential_aes_key: str = "lingshu_dev_aes_256_key_32bytes__change_me!!"

    # 适配器与开关
    identity_provider: str = "local"
    notify_provider: str = "in_app"
    use_mock_adapters: bool = True
    # 演示角色免密切换：与 use_mock_adapters 解耦，关闭 Mock 适配器（使用真实模型）时仍可开启
    demo_switch_enabled: bool = False

    airgap_mode: bool = False
    mock_local_gpu_down: bool = False

    # 模型端点（OpenAI 兼容：Ollama / vLLM / DeepSeek / 百炼）
    local_llm_base_url: str = ""
    local_llm_api_key: str = "ollama"
    local_llm_model: str = "qwen2.5:14b"
    # Ollama 的 qwen3.x 默认开启思考；none 表示关闭 reasoning，直接产出 content
    local_llm_reasoning_effort: str = "none"
    cloud_llm_reasoning_effort: str = ""
    llm_timeout_sec: int = 120
    local_embedding_model: str = "bge-large-zh-v1.5"
    # 本地 BGE 向量服务（lingshu-hub-docker/embedding-service）；留空则使用内置哈希向量
    embedding_base_url: str = "http://127.0.0.1:8090"
    embedding_timeout_sec: int = 60
    # 本地精排（bge-reranker-v2-m3，OpenAI 无关）；留空使用 Mock 精排
    reranker_base_url: str = ""
    rerank_score_threshold: float = 0.65
    rerank_top_k: int = 5
    retrieval_top_k: int = 20
    rrf_k: int = 60
    cloud_llm_base_url: str = ""
    cloud_llm_api_key: str = ""
    cloud_llm_model: str = "deepseek-chat"

    # 沙箱
    sandbox_runner_url: str = "http://127.0.0.1:8100"

    # 存储
    storage_backend: str = "local"
    local_storage_dir: str = "./_storage"
    minio_endpoint: str = "localhost:9010"
    minio_access_key: str = "lingshu_minio"
    minio_secret_key: str = "lingshu_minio_secret"
    minio_bucket: str = "lingshu-docs"

    # 业务参数
    embedding_dim: int = 1024
    # BGE 余弦相似度基线较高，相关片段通常在 0.55~0.85
    rag_score_threshold: float = 0.5

    @property
    def storage_path(self) -> Path:
        p = Path(self.local_storage_dir)
        return p if p.is_absolute() else (ROOT_DIR / p)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
#ci测试