from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: str = "sqlite:///./wedsnap.db"
    secret_key: str = "change-me"
    cookie_secure: bool = False
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    frontend_origin: str = "http://localhost:3000"
    guest_base_url: str = "http://localhost:3000"  # origin used inside QR codes
    data_dir: str = "./data"
    models_dir: str = "./models"
    face_match_threshold: float = 0.363   # cosine; OpenCV's documented SFace threshold
    face_min_score: float = 0.7
    face_min_size_px: int = 40
    face_max_edge: int = 1280             # 1280 saves ~140 MB RAM vs 2048 in YuNet ONNX (raise on larger servers)
    signed_url_ttl_minutes: int = 120
    worker_embedded: bool = False         # run the worker inside the API process (handy on a laptop)
    upload_workers: int = 1               # bounded for 512 MB RAM; raise to 4 on a larger server/laptop
    face_workers: int = 1                 # bounded for 512 MB RAM; raise to 2 on a larger server/laptop
    job_lease_seconds: int = 300          # reclaim crashed/stalled jobs after 5 minutes
    max_attempts: int = 8
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:3000/api/developer/drive/callback"
    smtp_host: str = ""            # e.g. smtp.gmail.com (leave empty until email is set up)
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""        # for Gmail this is an "app password", not your normal password
    smtp_from: str = ""            # e.g. WedSnap <you@gmail.com>
    max_failed_logins: int = 5
    lockout_minutes: int = 15


    @property
    def staging_dir(self): return f"{self.data_dir}/staging"
    @property
    def cache_dir(self): return f"{self.data_dir}/cache"
    @property
    def local_storage_dir(self): return f"{self.data_dir}/local_storage"
    @property
    def backups_dir(self): return f"{self.data_dir}/backups"
    @property
    def covers_dir(self): return f"{self.data_dir}/assets/covers"
    @property
    def logos_dir(self): return f"{self.data_dir}/assets/logos"


settings = Settings()

if settings.app_env == "production" and (settings.secret_key == "change-me" or not settings.cookie_secure):
    raise RuntimeError("Production requires a real SECRET_KEY and COOKIE_SECURE=true")
