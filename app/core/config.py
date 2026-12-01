"""Y's Blog v2.0 — 应用配置。

所有配置经 pydantic-settings 从环境变量读取，代码中零硬编码密钥。
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 服务
    PORT: int = 8000                      # 容器内 uvicorn 端口（仅内网）
    BASE_URL: str = "http://localhost"    # 对外基地址（RSS 等链接用）
    ENV: str = "development"              # development | production

    # 路径
    DATABASE_DIR: Path = Path("data")     # SQLite 数据库目录
    UPLOAD_DIR: Path = Path("uploads")    # 私有上传目录（Nginx 不可直达）
    LOG_DIR: Path = Path("logs")          # 审计日志目录

    # 认证
    JWT_SECRET: str = ""                  # 必须由环境变量/.env 提供
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 7
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = ""              # 仅 init_admin.py 首次建号读取

    # CORS：白名单，逗号分隔，禁止 *
    CORS_ORIGINS: str = "http://localhost:8081,http://localhost:3001,http://localhost:3000"

    # HTTPS 就绪后设 ENABLE_HSTS=1，注入 Strict-Transport-Security
    ENABLE_HSTS: bool = False

    # AI 中心（OpenAI 兼容接口；密钥仅存服务端，绝不下发前端）
    AI_API_KEY: str = ""
    AI_BASE_URL: str = "https://api.openai.com/v1"
    AI_MODEL: str = "gpt-4o-mini"
    AI_TIMEOUT: int = 60             # 单次上游请求超时（秒），可被数据库配置覆盖
    AI_MAX_RESPONSE_BYTES: int = 524288   # 上游响应体读取上限（512KB），防超大响应
    AI_CONFIG_ENCRYPTION_KEY: str = ""    # 主密钥（≥16 字符）；不配置则禁止入库保存 API Key
    AI_RATE_WINDOW: int = 60         # 聊天限流窗口（秒）
    AI_RATE_MAX: int = 10            # 窗口内最多聊天次数（验收测试可临时放宽）

    # AI Agent（P0 只读工具；关闭后退化为纯文本聊天）
    AGENT_ENABLED: bool = True
    AGENT_MAX_ROUNDS: int = 5        # 模型→工具→模型 的最大轮次（P0 授权要求 5）
    AGENT_MAX_TOOL_CALLS: int = 6    # 单次请求内允许的工具调用总数
    AGENT_TOOL_TIMEOUT: int = 5      # 单个工具执行超时（秒）
    # 工具白名单（逗号分隔）。空=注册表内全部；P0 验收可设为
    # "search_space,list_todos,list_projects,list_pomodoro,list_files"
    AGENT_TOOL_ALLOWLIST: str = ""
    AGENT_ALLOW_WRITE: bool = False  # 写工具（P1）默认关闭；启用需显式设 1，且写入一律二次确认
    AGENT_ACTION_TTL: int = 300      # 待确认动作有效期（秒）

    @property
    def agent_tool_allowlist(self) -> set[str]:
        return {n.strip() for n in self.AGENT_TOOL_ALLOWLIST.split(",") if n.strip()}

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        for p in (self.DATABASE_DIR, self.UPLOAD_DIR, self.LOG_DIR,
                  self.UPLOAD_DIR / "music", self.UPLOAD_DIR / "cloud"):
            p.mkdir(parents=True, exist_ok=True)


settings = Settings()
