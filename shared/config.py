from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # MQTT
    mqtt_host: str = "localhost"
    mqtt_port: int = 18830
    mqtt_alt_host: str = "localhost"
    mqtt_alt_port: int = 18831
    mqtt_keepalive: int = 60

    # AWS
    aws_region: str = "us-east-1"
    aws_endpoint_url: str = ""  # empty = real AWS; set to http://localhost:4566 for LocalStack
    dynamodb_table: str = "campuspulse-events"
    sqs_queue_url: str = ""
    api_gateway_url: str = ""

    # Fog
    fog_id: str = "fog-a"
    fog_building_id: str = "A"
    fog_aggregation_window: int = 30
    fog_heartbeat_interval: float = 2.0
    fog_failover_timeout: float = 6.0

    # Control plane
    control_plane_host: str = "localhost"
    control_plane_port: int = 8000

    # Edge simulator
    edge_buildings: int = 3
    edge_rooms: int = 4
    edge_interval: float = 2.0
    edge_mode: str = "fog-cloud"
    edge_seed: int = 42

    @property
    def boto3_kwargs(self) -> dict:
        kwargs: dict = {"region_name": self.aws_region}
        if self.aws_endpoint_url:
            kwargs["endpoint_url"] = self.aws_endpoint_url
        return kwargs

    @property
    def is_localstack(self) -> bool:
        return bool(self.aws_endpoint_url)


settings = Settings()
