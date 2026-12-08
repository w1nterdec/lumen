"""refresh token 吊销 —— jti 落 Redis，真的能作废。

为什么需要：`security.py` 一直在 token 里生成 `jti`，但从来没有存储或校验。
后果是「改密码 / 删号」之后，旧的 refresh token 仍能在 30 天有效期内换出
新的 access token —— 事后收不回来。

策略（乐观 + 可退）：
* 签发 refresh 时登记 jti，TTL 等于该 token 的剩余寿命；
* 刷新时 jti 必须仍在册，否则 401；
* 旋转（刷新成功）后作废旧 jti，旧 token 不能二次使用；
* 删号 / 改密时清空该用户全部 jti。

Redis 不可用时**放行**（fail-open）并记 warning：限流和吊销都是加固手段，
不是身份校验；为了它们把登录整体打死，比被重放更糟。可用性优先，日志留痕。
"""
import logging

logger = logging.getLogger(__name__)


def _client():
    try:
        from .queue import _get_client

        return _get_client()
    except Exception:  # Redis 客户端建不起来
        raise


def _client_or_none():
    """调用方一律走这个：Redis 建不起来 / 调用炸了都当"不可用"处理。"""
    try:
        return _client()
    except Exception:  # noqa: BLE001
        return None


def _key(jti: str) -> str:
    return f"lumen:rt:{jti}"


def _user_key(user_id: str) -> str:
    return f"lumen:rtu:{user_id}"


def remember(jti: str, user_id: str, ttl_seconds: int) -> None:
    """登记一个刚签发的 refresh token。"""
    client = _client_or_none()
    if client is None:
        return
    ttl = max(1, int(ttl_seconds))
    try:
        client.setex(_key(jti), ttl, user_id)
        client.sadd(_user_key(user_id), jti)
        client.expire(_user_key(user_id), ttl)
    except Exception as exc:  # noqa: BLE001
        logger.warning("refresh jti 登记失败（不影响签发）: %s", exc)


def is_active(jti: str) -> bool | None:
    """True = 在册；False = 已吊销/未知；None = Redis 不可用，无法判断。"""
    client = _client_or_none()
    if client is None:
        return None
    try:
        return client.exists(_key(jti)) == 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("refresh jti 校验失败，放行: %s", exc)
        return None


def forget(jti: str) -> None:
    """作废单个 refresh token（旋转时用）。"""
    client = _client_or_none()
    if client is None:
        return
    try:
        owner = client.get(_key(jti))
        client.delete(_key(jti))
        if owner:
            client.srem(_user_key(owner.decode() if isinstance(owner, bytes) else owner), jti)
    except Exception as exc:  # noqa: BLE001
        logger.warning("refresh jti 作废失败: %s", exc)


def forget_all(user_id: str) -> int:
    """清空某个用户全部 refresh token（删号 / 改密）。返回清掉的个数。"""
    client = _client_or_none()
    if client is None:
        return 0
    try:
        jtis = client.smembers(_user_key(user_id))
        n = 0
        for raw in jtis:
            jti = raw.decode() if isinstance(raw, bytes) else raw
            client.delete(_key(jti))
            n += 1
        client.delete(_user_key(user_id))
        return n
    except Exception as exc:  # noqa: BLE001
        logger.warning("清空用户 refresh token 失败: %s", exc)
        return 0