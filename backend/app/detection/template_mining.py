"""模板聚类：参数掩码 + 模板指纹（Drain3 的轻量可替换实现，PRODUCT_SPEC §5.5）。

掩码规则（按序）：引号内容 → UUID/32hex → IP → 数字 → 路径分隔段。
fingerprint = sha256(masked_template)；同模板参数变化的事件归为一组。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_MASK_QUOTES = re.compile(r'"[^"]*"|\'[^\']*\'')
_MASK_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
    r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_MASK_HEX32 = re.compile(r"\b[0-9a-fA-F]{16,64}\b")
_MASK_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_MASK_NUM = re.compile(r"\b\d+\b")


def mask_message(message: str) -> str:
    text = _MASK_QUOTES.sub('"∅"', message)
    text = _MASK_UUID.sub("<UUID>", text)
    text = _MASK_HEX32.sub("<HEX>", text)
    text = _MASK_IP.sub("<IP>", text)
    text = _MASK_NUM.sub("<N>", text)
    return text


def fingerprint(message: str) -> str:
    return hashlib.sha256(mask_message(message).encode("utf-8")).hexdigest()[:32]


@dataclass
class Cluster:
    fingerprint: str
    template: str
    events: list[dict]

    @property
    def title(self) -> str:
        template = self.template
        return template[:280]


class MaskingTemplateClusterer:
    """按掩码模板分组事件。"""

    def __init__(self) -> None:
        self._clusters: dict[str, Cluster] = {}

    def add(self, event: dict) -> None:
        message = str(event.get("message", ""))
        fp = fingerprint(message)
        cluster = self._clusters.get(fp)
        if cluster is None:
            cluster = Cluster(fingerprint=fp, template=mask_message(message), events=[])
            self._clusters[fp] = cluster
        cluster.events.append(event)

    def clusters(self) -> list[Cluster]:
        return list(self._clusters.values())
