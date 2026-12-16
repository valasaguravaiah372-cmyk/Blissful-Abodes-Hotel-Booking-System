"""AWS DynamoDB client, table management, and data repository for Blissful Abodes."""

from decimal import Decimal
import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config as BotoConfig
from botocore.exceptions import (
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
    PartialCredentialsError,
)
from config import Config, reload_aws_settings

_BOTO_CONFIG = BotoConfig(
    connect_timeout=8,
    read_timeout=15,
    retries={"max_attempts": 3, "mode": "standard"},
)


def _to_dynamodb(value):
    """Recursively convert Python floats into DynamoDB-compatible Decimals."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamodb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamodb(v) for v in value]
    return value


def _from_dynamodb(value):
    """Recursively convert DynamoDB Decimals back into Python int or float."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: _from_dynamodb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamodb(v) for v in value]
    return value


def get_dynamodb_resource():
    """Create a boto3 DynamoDB resource using IAM Role or latest .env credentials."""
    aws = reload_aws_settings()
    kwargs = {"region_name": aws["aws_default_region"], "config": _BOTO_CONFIG}
    if aws["use_local_dynamodb"] and aws["dynamodb_endpoint_url"]:
        kwargs["endpoint_url"] = aws["dynamodb_endpoint_url"]
    if aws["aws_access_key_id"] and aws["aws_secret_access_key"]:
        kwargs["aws_access_key_id"] = aws["aws_access_key_id"]
        kwargs["aws_secret_access_key"] = aws["aws_secret_access_key"]
    return boto3.resource("dynamodb", **kwargs)


def get_friendly_dynamodb_error(exc: Exception) -> str:
    """Convert AWS/botocore exceptions into clear, actionable error messages."""
    aws = reload_aws_settings()
    region = aws["aws_default_region"]
    if isinstance(exc, (NoCredentialsError, PartialCredentialsError)):
        return (
            "AWS credentials not found. Set AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, "
            "and AWS_DEFAULT_REGION in .env (or attach BlissfulAbodesEC2Role on EC2)."
        )
    if isinstance(exc, (EndpointConnectionError, ConnectTimeoutError)):
        return (
            f"Cannot reach AWS DynamoDB in region '{region}'. "
            "Check your internet connection and AWS_DEFAULT_REGION in .env."
        )
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("UnrecognizedClientException", "InvalidSignatureException", "InvalidClientTokenId"):
            return (
                "Invalid AWS credentials in .env. Verify AWS_ACCESS_KEY_ID, "
                "AWS_SECRET_ACCESS_KEY, and AWS_DEFAULT_REGION."
            )
        if code == "AccessDeniedException":
            return (
                "AWS IAM permission denied for DynamoDB. Ensure your IAM user/role "
                "allows DynamoDB actions on BlissfulAbodes_* tables and /index/*."
            )
        if code == "ResourceNotFoundException":
            return (
                f"DynamoDB tables were not found in region '{region}'. "
                "Run: python -m database.seed_data"
            )
        return f"AWS DynamoDB error ({code}): {exc.response.get('Error', {}).get('Message', str(exc))}"
    return f"Database connection error: {exc}"


def verify_dynamodb_connection(auto_create_tables: bool = False) -> tuple[bool, str]:
    """Verify real AWS DynamoDB connectivity and ensure required tables are ACTIVE."""
    try:
        aws = reload_aws_settings()
        if auto_create_tables:
            ensure_tables_exist()
        client = get_dynamodb_resource().meta.client
        client.list_tables(Limit=1)

        missing_or_inactive = []
        for table_name in (
            aws["users_table"],
            aws["rooms_table"],
            aws["bookings_table"],
        ):
            try:
                desc = client.describe_table(TableName=table_name)
                status = desc["Table"]["TableStatus"]
                if status != "ACTIVE":
                    missing_or_inactive.append(f"{table_name} ({status})")
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                    missing_or_inactive.append(f"{table_name} (missing)")
                else:
                    raise

        if missing_or_inactive:
            return (
                False,
                "DynamoDB connected, but required tables are not ready: "
                + ", ".join(missing_or_inactive)
                + ". Run: python -m database.seed_data",
            )
        return True, "AWS DynamoDB Connected Successfully"
    except Exception as exc:
        return False, get_friendly_dynamodb_error(exc)


def _table(table_kind: str):
    """Return a DynamoDB Table object using the latest configured table names."""
    aws = reload_aws_settings()
    table_map = {
        "users": aws["users_table"],
        "rooms": aws["rooms_table"],
        "bookings": aws["bookings_table"],
    }
    table_name = table_map.get(table_kind, table_kind)
    return get_dynamodb_resource().Table(table_name)


def _scan_all(table) -> list[dict]:
    """Scan all pages of a DynamoDB table and normalize Decimals."""
    items = []
    response = table.scan()
    items.extend(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    return [_from_dynamodb(item) for item in items]


def _query_all(table, **query_kwargs) -> list[dict]:
    """Query all pages of a DynamoDB table or GSI and normalize Decimals."""
    items = []
    response = table.query(**query_kwargs)
    items.extend(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.query(
            ExclusiveStartKey=response["LastEvaluatedKey"], **query_kwargs
        )
        items.extend(response.get("Items", []))
    return [_from_dynamodb(item) for item in items]


def ensure_tables_exist() -> list[str]:
    """Create the three Blissful Abodes DynamoDB tables if they do not exist."""
    aws = reload_aws_settings()
    resource = get_dynamodb_resource()
    client = resource.meta.client
    existing = set(client.list_tables().get("TableNames", []))
    created = []

    table_definitions = [
        {
            "TableName": aws["users_table"],
            "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "email", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "EmailIndex",
                    "KeySchema": [{"AttributeName": "email", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            "BillingMode": "PAY_PER_REQUEST",
        },
        {
            "TableName": aws["rooms_table"],
            "KeySchema": [{"AttributeName": "room_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "room_id", "AttributeType": "S"},
                {"AttributeName": "room_number", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "RoomNumberIndex",
                    "KeySchema": [{"AttributeName": "room_number", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            "BillingMode": "PAY_PER_REQUEST",
        },
        {
            "TableName": aws["bookings_table"],
            "KeySchema": [{"AttributeName": "booking_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "booking_id", "AttributeType": "S"},
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "room_id", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "UserBookingsIndex",
                    "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "RoomBookingsIndex",
                    "KeySchema": [{"AttributeName": "room_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
            "BillingMode": "PAY_PER_REQUEST",
        },
    ]

    for definition in table_definitions:
        name = definition["TableName"]
        if name not in existing:
            client.create_table(**definition)
            created.append(name)

    for name in created:
        waiter = client.get_waiter("table_exists")
        waiter.wait(TableName=name)

    return created


# ============================================================
# Users Repository
# ============================================================

def get_user_by_email(email: str) -> dict | None:
    """Look up a user by normalized email using EmailIndex GSI."""
    table = _table("users")
    items = _query_all(
        table,
        IndexName="EmailIndex",
        KeyConditionExpression=Key("email").eq(email.strip().lower()),
    )
    return items[0] if items else None


def get_user_by_id(user_id: str) -> dict | None:
    """Fetch a single user by primary key user_id."""
    table = _table("users")
    resp = table.get_item(Key={"user_id": user_id})
    item = resp.get("Item")
    return _from_dynamodb(item) if item else None


def create_user(user_doc: dict) -> dict:
    """Insert a new user record if user_id does not already exist."""
    table = _table("users")
    table.put_item(
        Item=_to_dynamodb(user_doc),
        ConditionExpression="attribute_not_exists(user_id)",
    )
    return user_doc


def list_users() -> list[dict]:
    """Return all user accounts."""
    return _scan_all(_table("users"))


def update_user_status(user_id: str, is_active: bool) -> bool:
    """Activate or deactivate a user account."""
    table = _table("users")
    table.update_item(
        Key={"user_id": user_id},
        UpdateExpression="SET is_active = :val",
        ExpressionAttributeValues={":val": bool(is_active)},
    )
    return True


def update_user_profile(user_id: str, updates: dict) -> dict | None:
    """Update allowed user profile attributes safely."""
    if not updates:
        return get_user_by_id(user_id)

    table = _table("users")
    expr_names = {}
    expr_values = {}
    set_clauses = []

    for idx, (key, val) in enumerate(updates.items()):
        name_token = f"#uk{idx}"
        val_token = f":uv{idx}"
        expr_names[name_token] = key
        expr_values[val_token] = _to_dynamodb(val)
        set_clauses.append(f"{name_token} = {val_token}")

    try:
        resp = table.update_item(
            Key={"user_id": user_id},
            UpdateExpression="SET " + ", ".join(set_clauses),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ConditionExpression="attribute_exists(user_id)",
            ReturnValues="ALL_NEW",
        )
        return _from_dynamodb(resp.get("Attributes"))
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return None
        raise


def check_dynamodb_health() -> dict:
    """Verify live AWS DynamoDB connectivity and table readiness."""
    aws = reload_aws_settings()
    client = get_dynamodb_resource().meta.client
    tables = {}
    all_ready = True
    for table_name in (
        aws["users_table"],
        aws["rooms_table"],
        aws["bookings_table"],
    ):
        try:
            desc = client.describe_table(TableName=table_name)
            status = desc["Table"]["TableStatus"]
            tables[table_name] = status
            if status != "ACTIVE":
                all_ready = False
        except Exception as exc:
            tables[table_name] = f"ERROR: {type(exc).__name__}"
            all_ready = False
    return {"connected": all_ready, "tables": tables}


def delete_user_by_id(user_id: str) -> bool:
    """Delete a user record by user_id."""
    table = _table("users")
    table.delete_item(Key={"user_id": user_id})
    return True


# ============================================================
# Rooms Repository
# ============================================================

def list_rooms() -> list[dict]:
    """Return all rooms in the hotel."""
    return _scan_all(_table("rooms"))


def get_room_by_id(room_id: str) -> dict | None:
    """Fetch a room by primary key room_id."""
    table = _table("rooms")
    resp = table.get_item(Key={"room_id": room_id})
    item = resp.get("Item")
    return _from_dynamodb(item) if item else None


def get_room_by_number(room_number: str) -> dict | None:
    """Look up a room by room_number via RoomNumberIndex GSI."""
    table = _table("rooms")
    items = _query_all(
        table,
        IndexName="RoomNumberIndex",
        KeyConditionExpression=Key("room_number").eq(str(room_number).strip()),
    )
    return items[0] if items else None


def create_room(room_doc: dict) -> dict:
    """Insert a new room record."""
    table = _table("rooms")
    table.put_item(
        Item=_to_dynamodb(room_doc),
        ConditionExpression="attribute_not_exists(room_id)",
    )
    return room_doc


def update_room(room_id: str, updates: dict) -> dict | None:
    """Apply partial field updates to a room item safely."""
    if not updates:
        return get_room_by_id(room_id)

    table = _table("rooms")
    expr_names = {}
    expr_values = {}
    set_clauses = []

    for idx, (key, val) in enumerate(updates.items()):
        name_token = f"#k{idx}"
        val_token = f":v{idx}"
        expr_names[name_token] = key
        expr_values[val_token] = _to_dynamodb(val)
        set_clauses.append(f"{name_token} = {val_token}")

    try:
        resp = table.update_item(
            Key={"room_id": room_id},
            UpdateExpression="SET " + ", ".join(set_clauses),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ConditionExpression="attribute_exists(room_id)",
            ReturnValues="ALL_NEW",
        )
        return _from_dynamodb(resp.get("Attributes"))
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return None
        raise


def delete_room_by_id(room_id: str) -> bool:
    """Delete a room record."""
    table = _table("rooms")
    table.delete_item(Key={"room_id": room_id})
    return True


# ============================================================
# Bookings Repository
# ============================================================

def list_bookings() -> list[dict]:
    """Return all bookings across the hotel."""
    return _scan_all(_table("bookings"))


def list_bookings_by_user(user_id: str) -> list[dict]:
    """Return all bookings belonging to a specific guest."""
    table = _table("bookings")
    return _query_all(
        table,
        IndexName="UserBookingsIndex",
        KeyConditionExpression=Key("user_id").eq(user_id),
    )


def list_bookings_by_room(room_id: str) -> list[dict]:
    """Return all bookings for a specific room."""
    table = _table("bookings")
    return _query_all(
        table,
        IndexName="RoomBookingsIndex",
        KeyConditionExpression=Key("room_id").eq(room_id),
    )


def get_booking_by_id(booking_id: str) -> dict | None:
    """Fetch a single booking by primary key booking_id."""
    table = _table("bookings")
    resp = table.get_item(Key={"booking_id": booking_id})
    item = resp.get("Item")
    return _from_dynamodb(item) if item else None


def create_booking(booking_doc: dict) -> dict:
    """Insert a new booking record, ensuring booking_id uniqueness."""
    table = _table("bookings")
    table.put_item(
        Item=_to_dynamodb(booking_doc),
        ConditionExpression="attribute_not_exists(booking_id)",
    )
    return booking_doc


def update_booking_status(booking_id: str, status: str) -> dict | None:
    """Update a reservation's status."""
    table = _table("bookings")
    resp = table.update_item(
        Key={"booking_id": booking_id},
        UpdateExpression="SET #s = :status",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":status": status},
        ReturnValues="ALL_NEW",
    )
    attrs = resp.get("Attributes")
    return _from_dynamodb(attrs) if attrs else None


if __name__ == "__main__":
    ok, status_msg = verify_dynamodb_connection(auto_create_tables=False)
    print(status_msg)
    raise SystemExit(0 if ok else 1)
