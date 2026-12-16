"""演示数据纯生成器：确定性生成客户/保单/合同档案/状态流转/审计记录。

设计要点：
- 不依赖数据库、对象存储、加密库或框架，只接收公开数据快照与注入的当前时间；
- 所有的时间字段为 UTC naive datetime（与数据库 DATETIME 约定一致），微秒为 0；
- 证件号（身份证/统一社会信用代码）按国标校验位算法合成，仅保证格式真实，
  不对应任何真实个人或企业；手机号使用示例号段；
- 状态流转逐一经过 `domain.status_machine.transition()` 校验，保证时间线合法；
- 相同 (archives_target, seed, now, sources) 生成结果完全一致。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResourceType,
    AuditResult,
    FileCategory,
    IdType,
    RoleCode,
    StatusAction,
    UserStatus,
)
from app.domain.file_rules import CANONICAL_MIME
from app.domain.identity import mask_id_number, normalize_id_number, validate_id_number
from app.domain.status_machine import requires_reason, transition

DEMO_ARCHIVES_DEFAULT = 12000
DEMO_SEED_DEFAULT = 20261217
ARCHIVE_MONTH_WINDOW = 24
LOCAL_TZ = timezone(timedelta(hours=8))
_LOCAL_OFFSET = timedelta(hours=8)

_ID_CARD_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CARD_CHECK = "10X98765432"
_USCC_CHARSET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


@dataclass(frozen=True, slots=True)
class DemoSourceData:
    """公开数据快照（非敏感文本）：常见姓名、上市公司简称、县级行政区划码。"""

    person_names: tuple[str, ...]
    company_names: tuple[str, ...]
    area_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DemoUserSpec:
    """需要 get-or-create 的演示用户（密码不在此生成，由 CLI 按环境变量/随机决定）。"""

    username: str
    real_name: str
    phone: str | None
    status: UserStatus
    role_codes: tuple[RoleCode, ...]


@dataclass(frozen=True, slots=True)
class DemoProductSpec:
    code: str
    name: str
    prefix: str
    weight: int


@dataclass(frozen=True, slots=True)
class DemoCustomer:
    ref: str
    name: str
    id_type: IdType
    id_number: str  # 规范化明文，由 CLI 加密/摘要/脱敏后入库，不入库明文
    id_number_masked: str
    phone: str | None
    is_organization: bool
    created_by_username: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DemoPolicy:
    ref: str
    policy_number: str
    product_code: str
    policyholder_ref: str
    insured_ref: str
    effective_date: date
    expiry_date: date
    remark: str | None
    created_by_username: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DemoStatusLog:
    from_status: ArchiveStatus | None
    to_status: ArchiveStatus
    action: StatusAction
    reason: str | None
    operator_username: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DemoArchive:
    ref: str
    policy_ref: str
    contract_name: str
    category: FileCategory
    original_filename: str
    file_ext: str
    mime_type: str
    remark: str | None
    status: ArchiveStatus
    registered_by_username: str
    registered_at: datetime
    archived_at: datetime | None
    updated_at: datetime
    status_logs: tuple[DemoStatusLog, ...]


@dataclass(frozen=True, slots=True)
class DemoAuditEntry:
    username: str | None
    action: AuditAction
    resource_type: AuditResourceType
    resource_ref: str | None  # CUS-/POL-/ARC- ref 或用户名，由 CLI 映射为数据库 ID
    result: AuditResult
    detail: dict[str, Any] | None
    ip_address: str
    request_id: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DemoDataset:
    users: tuple[DemoUserSpec, ...]
    customers: tuple[DemoCustomer, ...]
    policies: tuple[DemoPolicy, ...]
    archives: tuple[DemoArchive, ...]
    audits: tuple[DemoAuditEntry, ...]


DEMO_PRODUCTS: tuple[DemoProductSpec, ...] = (
    DemoProductSpec("MEDICAL", "医疗险", "MED", 22),
    DemoProductSpec("CRITICAL_ILLNESS", "重疾险", "CI", 18),
    DemoProductSpec("ACCIDENT", "意外险", "ACC", 15),
    DemoProductSpec("TERM_LIFE", "定期寿险", "TL", 12),
    DemoProductSpec("AUTO", "机动车辆保险", "AUTO", 10),
    DemoProductSpec("WHOLE_LIFE", "终身寿险", "WL", 7),
    DemoProductSpec("ANNUITY", "年金保险", "ANN", 6),
    DemoProductSpec("PROPERTY", "企业财产险", "PROP", 4),
    DemoProductSpec("HOME", "家庭财产保险", "HOME", 3),
    DemoProductSpec("TRAVEL", "旅游意外险", "TRV", 3),
)

# 种子脚本已创建 5 个险种；演示数据额外补充以下 5 个通用险种
EXTRA_DEMO_PRODUCTS: tuple[tuple[str, str], ...] = (
    ("WHOLE_LIFE", "终身寿险"),
    ("ANNUITY", "年金保险"),
    ("AUTO", "机动车辆保险"),
    ("HOME", "家庭财产保险"),
    ("TRAVEL", "旅游意外险"),
)

DEMO_USERS: tuple[DemoUserSpec, ...] = (
    DemoUserSpec("wangfang", "王芳", "13800001001", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("liqiang", "李强", "13800001002", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("zhangmin", "张敏", "13800001003", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("liuyang", "刘洋", "13800001004", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("chenjing", "陈静", "13800001005", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("zhaolei", "赵磊", "13800001006", UserStatus.ACTIVE, (RoleCode.BUSINESS,)),
    DemoUserSpec("sunli", "孙丽", "13800001007", UserStatus.ACTIVE, (RoleCode.CLAIMS,)),
    DemoUserSpec("zhoutao", "周涛", "13800001008", UserStatus.ACTIVE, (RoleCode.CLAIMS,)),
    DemoUserSpec("wuting", "吴婷", "13800001009", UserStatus.ACTIVE, (RoleCode.SERVICE,)),
    DemoUserSpec("xuming", "徐明", "13800001010", UserStatus.ACTIVE, (RoleCode.SERVICE,)),
    DemoUserSpec("zhenghao", "郑浩", "13800001011", UserStatus.PENDING, (RoleCode.BUSINESS,)),
    DemoUserSpec("machao", "马超", "13800001012", UserStatus.DISABLED, (RoleCode.BUSINESS,)),
)

_BUSINESS_REGISTRAR_WEIGHTS = (25, 20, 18, 15, 12, 10)

_CORRECTION_REASONS: tuple[str, ...] = (
    "合同扫描件缺少签章页，请重新上传完整版本",
    "投保人签字不清晰，请补传清晰扫描件",
    "身份证复印件已过期，请更新证件影像",
    "保单号与合同文本不一致，请核对后补正",
    "影像件缺页，请补充上传完整合同",
)
_RETURN_PENDING_REASONS: tuple[str, ...] = (
    "归档后发现合同信息有误，退回待归档后重新核对",
    "需补充批单后重新归档",
    "合同名称与保单信息不一致，退回修正",
)
_VOID_REASONS: tuple[str, ...] = (
    "客户撤单，档案作废",
    "重复登记，作废多余档案",
    "信息录入错误，原档案作废后重新登记",
    "保单超过犹豫期退保，合同作废",
)

_ARCHIVE_REMARKS: tuple[str, ...] = (
    "客户补传",
    "扫描件清晰",
    "电子签章",
    "邮寄原件已收",
    "现场提交",
)
_POLICY_REMARKS: tuple[str, ...] = (
    "续保客户",
    "银行渠道",
    "个险渠道",
    "老客户转介绍",
)

_ENDORSEMENT_NAMES: tuple[str, ...] = (
    "批单（投保人信息变更）",
    "批单（受益人变更）",
    "批单（保险金额调整）",
    "批单（保险期间变更）",
    "批单（联系方式变更）",
    "批单（被保险人信息变更）",
)
_ATTACHMENT_NAMES: tuple[str, ...] = (
    "投保单",
    "人身保险投保提示书",
    "健康告知书",
    "受益人指定书",
    "电子投保确认书",
    "身份证明复印件",
    "银行账户信息确认书",
)
_PERSON_IMAGE_NAMES: tuple[str, ...] = (
    "身份证影像件",
    "投保人签名影像",
    "银行卡影像件",
    "体检报告影像",
)
_ORG_IMAGE_NAMES: tuple[str, ...] = (
    "营业执照影像件",
    "公章印鉴影像",
    "法定代表人身份证明影像",
)

_EXT_WEIGHTS: dict[FileCategory, tuple[tuple[str, int], ...]] = {
    FileCategory.MAIN_CONTRACT: (("pdf", 82), ("ofd", 12), ("jpg", 4), ("png", 2)),
    FileCategory.ENDORSEMENT: (("pdf", 66), ("ofd", 10), ("jpg", 15), ("png", 9)),
    FileCategory.ATTACHMENT: (("pdf", 64), ("ofd", 8), ("jpg", 16), ("png", 12)),
    FileCategory.IMAGE: (("jpg", 40), ("jpeg", 22), ("png", 38)),
}

_ACTIVE_BUSINESS_USERNAMES: tuple[str, ...] = tuple(
    u.username
    for u in DEMO_USERS
    if u.status is UserStatus.ACTIVE and RoleCode.BUSINESS in u.role_codes
)
_ACTIVE_DEMO_USERNAMES: tuple[str, ...] = tuple(
    u.username for u in DEMO_USERS if u.status is UserStatus.ACTIVE
)


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        # 2 月 29 日加年落到 2 月 28 日
        return value.replace(year=value.year + years, day=28)


def id_card_check_digit(body17: str) -> str:
    """身份证号前 17 位计算第 18 位（ISO 7064 MOD 11-2）。"""
    total = sum(int(digit) * weight for digit, weight in zip(body17, _ID_CARD_WEIGHTS, strict=True))
    return _ID_CARD_CHECK[total % 11]


def uscc_check_digit(body17: str) -> str:
    """统一社会信用代码前 17 位按 GB 32100 计算校验位。"""
    total = sum(
        _USCC_CHARSET.index(char) * weight
        for char, weight in zip(body17, _USCC_WEIGHTS, strict=True)
    )
    return _USCC_CHARSET[(31 - total % 31) % 31]


class _DemoGenerator:
    """内部有状态生成器：用固定 seed 的 Random 驱动全部随机决策。"""

    def __init__(
        self,
        *,
        archives_target: int,
        seed: int,
        now: datetime,
        sources: DemoSourceData,
        admin_username: str,
    ) -> None:
        if archives_target < 1:
            raise ValueError("archives_target 必须大于等于 1")
        if not sources.person_names or not sources.company_names or not sources.area_codes:
            raise ValueError("公开数据快照不能为空")
        if not admin_username.strip():
            raise ValueError("admin_username 不能为空")

        self._rng = random.Random(seed)
        self._now = (
            now.astimezone(UTC).replace(tzinfo=None)
            if now.tzinfo is not None
            else now.replace(tzinfo=None)
        )
        self._now_local = self._now + _LOCAL_OFFSET
        self._target = archives_target
        self._admin_username = admin_username.strip()
        self._person_names = list(sources.person_names)
        self._company_names = list(sources.company_names)
        self._all_company_names = tuple(sources.company_names)
        self._area_codes = list(sources.area_codes)

        self._used_ids: dict[IdType, set[str]] = {id_type: set() for id_type in IdType}
        self._person_pool: list[DemoCustomer] = []
        self._org_pool: list[DemoCustomer] = []
        self._customers: list[DemoCustomer] = []
        self._policies: list[DemoPolicy] = []
        self._archives: list[DemoArchive] = []
        self._audits: list[DemoAuditEntry] = []
        self._used_policy_numbers: set[str] = set()
        self._customer_seq = 0
        self._policy_seq = 0
        self._archive_seq = 0
        self._month_weights = self._build_month_weights()
        self._all_active_usernames: tuple[str, ...] = (
            *_ACTIVE_DEMO_USERNAMES,
            self._admin_username,
        )

    # ---------- 随机与时间工具 ----------

    def _build_month_weights(self) -> tuple[float, ...]:
        # 0 = 当前月，23 = 最早月；近期权重更高并带 ±15% 波动
        weights: list[float] = []
        for months_ago in range(ARCHIVE_MONTH_WINDOW):
            base = 1.0 + 0.05 * (ARCHIVE_MONTH_WINDOW - 1 - months_ago)
            weights.append(base * self._rng.uniform(0.85, 1.15))
        return tuple(weights)

    def _month_window_local(self, months_ago: int) -> tuple[datetime, datetime]:
        total = self._now_local.year * 12 + (self._now_local.month - 1) - months_ago
        year, month = total // 12, total % 12 + 1
        month_start = datetime(year, month, 1, 0, 0, 0)
        next_total = total + 1
        next_year, next_month = next_total // 12, next_total % 12 + 1
        month_end = datetime(next_year, next_month, 1, 0, 0, 0) - timedelta(seconds=1)
        work_start = datetime(year, month, 1, 9, 0, 0)
        if month_end >= work_start:
            start, end = work_start, month_end
        else:
            start, end = month_start, month_end
        if months_ago == 0:
            cutoff = self._now_local - timedelta(hours=2)
            if cutoff > start:
                end = min(end, cutoff)
            else:
                # 月初/凌晨等极端时刻：退回到 now 之前的安全小窗口，保证不产生未来时间
                end = self._now_local - timedelta(minutes=5)
                start = max(month_start, end - timedelta(minutes=30))
                if start >= end:
                    start = end - timedelta(seconds=10)
                if start >= end:
                    start = end - timedelta(seconds=1)
        if end <= start:
            end = start + timedelta(seconds=1)
        return start, end

    def _registered_times(self, months_ago: int, count: int) -> list[datetime]:
        """在指定月份窗口内生成 count 个严格递增的登记时间（UTC naive）。"""
        start, end = self._month_window_local(months_ago)
        span = (end - start).total_seconds()
        base = start + timedelta(seconds=self._rng.uniform(0.0, span * 0.8))
        max_offset = max(0.0, min(6 * 3600.0, (end - base).total_seconds()))
        raw_offsets = sorted(self._rng.uniform(0.0, max_offset) for _ in range(count - 1))
        offsets = [0.0, *raw_offsets]
        result: list[datetime] = []
        prev: datetime | None = None
        for offset in offsets:
            local_dt = base + timedelta(seconds=round(offset))
            if local_dt > end:
                local_dt = end
            if prev is not None and local_dt <= prev:
                local_dt = min(prev + timedelta(seconds=1), end)
            if prev is not None and local_dt <= prev:
                local_dt = prev  # 极端窗口不足 1 秒时保持不倒退
            result.append((local_dt - _LOCAL_OFFSET).replace(microsecond=0))
            prev = local_dt
        return result

    def _follow_up_times(self, start: datetime, count: int) -> list[datetime]:
        """生成 count 个严格递增且不超过 now 的后续状态操作时间。"""
        if count == 0:
            return []
        available = max(1.0, (self._now - start).total_seconds() - 1.0)
        gaps = [self._rng.uniform(20 * 60, 3 * 24 * 3600) for _ in range(count)]
        total = sum(gaps)
        limit = available * 0.9
        if total > limit:
            gaps = [gap * (limit / total) for gap in gaps]
        times: list[datetime] = []
        current = start
        latest = self._now - timedelta(seconds=1)
        for gap in gaps:
            candidate = current + timedelta(seconds=max(1.0, round(gap)))
            if candidate > latest:
                candidate = latest
            times.append(candidate.replace(microsecond=0))
            current = candidate
        for index in range(1, len(times)):
            if times[index] <= times[index - 1]:
                times[index] = min(times[index - 1] + timedelta(seconds=1), latest)
        return times

    def _random_between(self, start: datetime, end: datetime) -> datetime:
        if end <= start:
            return start.replace(microsecond=0)
        seconds = (end - start).total_seconds()
        return (start + timedelta(seconds=round(self._rng.uniform(0.0, seconds)))).replace(
            microsecond=0
        )

    def _new_request_id(self) -> str:
        return f"{self._rng.getrandbits(128):032x}"

    def _new_ip(self) -> str:
        return (
            f"10.{self._rng.randint(0, 254)}.{self._rng.randint(0, 254)}."
            f"{self._rng.randint(1, 254)}"
        )

    # ---------- 客户 ----------

    def _next_customer_ref(self) -> str:
        self._customer_seq += 1
        return f"CUS-{self._customer_seq:06d}"

    def _new_person(self, creator: str, created_at: datetime) -> DemoCustomer:
        # 允许重名（现实中常见），由合成证件号保证客户唯一
        name = self._rng.choice(self._person_names)
        id_type = self._rng.choices(
            (IdType.ID_CARD, IdType.PASSPORT, IdType.OTHER), weights=(95, 3, 2)
        )[0]
        id_number = self._generate_unique_id(id_type)
        phone = (
            f"1380000{self._rng.randint(0, 9999):04d}" if self._rng.random() < 0.85 else None
        )
        customer = DemoCustomer(
            ref=self._next_customer_ref(),
            name=name,
            id_type=id_type,
            id_number=id_number,
            id_number_masked=mask_id_number(id_number),
            phone=phone,
            is_organization=False,
            created_by_username=creator,
            created_at=created_at,
        )
        self._customers.append(customer)
        self._person_pool.append(customer)
        return customer

    def _new_organization(self, creator: str, created_at: datetime) -> DemoCustomer:
        name = self._pop_random(self._company_names)
        if not name:
            name = f"{self._rng.choice(self._all_company_names)}分公司"
        id_number = self._generate_unique_id(IdType.CREDIT_CODE)
        phone = (
            f"{self._rng.choice(('010', '021', '020', '0755', '025', '0571', '028', '027'))}-"
            f"{self._rng.randint(60000000, 89999999)}"
            if self._rng.random() < 0.8
            else None
        )
        customer = DemoCustomer(
            ref=self._next_customer_ref(),
            name=name,
            id_type=IdType.CREDIT_CODE,
            id_number=id_number,
            id_number_masked=mask_id_number(id_number),
            phone=phone,
            is_organization=True,
            created_by_username=creator,
            created_at=created_at,
        )
        self._customers.append(customer)
        self._org_pool.append(customer)
        return customer

    def _pop_random(self, items: list[str]) -> str:
        if not items:
            return ""
        index = self._rng.randrange(len(items))
        last = items.pop()
        if index < len(items):
            chosen = items[index]
            items[index] = last
            return chosen
        return last

    def _pick_or_new_person(self, creator: str, created_at: datetime) -> DemoCustomer:
        # 只复用在该保单创建时间之前已存在的客户，避免「客户先于创建时间被引用」
        candidates = [c for c in self._person_pool if c.created_at <= created_at]
        if candidates and self._rng.random() < 0.45:
            return self._rng.choice(candidates)
        return self._new_person(creator, created_at)

    def _pick_or_new_org(self, creator: str, created_at: datetime) -> DemoCustomer:
        candidates = [c for c in self._org_pool if c.created_at <= created_at]
        if candidates and self._rng.random() < 0.45:
            return self._rng.choice(candidates)
        return self._new_organization(creator, created_at)

    def _generate_unique_id(self, id_type: IdType) -> str:
        for _ in range(1000):
            if id_type is IdType.ID_CARD:
                area = self._rng.choice(self._area_codes)
                birth = date.fromordinal(
                    self._rng.randint(date(1960, 1, 1).toordinal(), date(2005, 12, 31).toordinal())
                )
                sequence = self._rng.randint(1, 999)
                body = f"{area}{birth:%Y%m%d}{sequence:03d}"
                candidate = body + id_card_check_digit(body)
            elif id_type is IdType.PASSPORT:
                candidate = f"{self._rng.choice(('E', 'G'))}{self._rng.randint(0, 99999999):08d}"
            elif id_type is IdType.CREDIT_CODE:
                body = (
                    "91"
                    + self._rng.choice(self._area_codes)
                    + "".join(self._rng.choice(_USCC_CHARSET) for _ in range(9))
                )
                candidate = body + uscc_check_digit(body)
            else:
                candidate = f"JG{self._rng.randint(0, 99999999):08d}"
            normalized = validate_id_number(id_type, normalize_id_number(id_type, candidate))
            if normalized not in self._used_ids[id_type]:
                self._used_ids[id_type].add(normalized)
                return normalized
        raise RuntimeError(f"无法为证件类型 {id_type.value} 生成唯一号码")

    # ---------- 保单 ----------

    def _next_policy_ref(self) -> str:
        self._policy_seq += 1
        return f"POL-{self._policy_seq:06d}"

    def _new_policy_number(self, prefix: str, registered_local_date: date) -> str:
        for _ in range(1000):
            number = (
                f"{prefix}{registered_local_date:%Y%m%d}{self._rng.randint(0, 999999):06d}"
            )
            if number not in self._used_policy_numbers:
                self._used_policy_numbers.add(number)
                return number
        raise RuntimeError("无法生成唯一保单编号")

    def _next_archive_ref(self) -> str:
        self._archive_seq += 1
        return f"ARC-{self._archive_seq:06d}"

    def _policy_term(self, product_code: str, effective: date) -> date:
        if product_code == "TERM_LIFE":
            return _add_years(effective, self._rng.choice((10, 20, 30)))
        if product_code == "CRITICAL_ILLNESS":
            return _add_years(effective, self._rng.choice((20, 30)))
        if product_code == "WHOLE_LIFE":
            return _add_years(effective, 30)
        if product_code == "ANNUITY":
            return _add_years(effective, self._rng.choice((10, 20)))
        if product_code in {"HOME", "PROPERTY"}:
            return _add_years(effective, self._rng.choice((1, 3, 5)))
        if product_code == "TRAVEL":
            return effective + timedelta(days=self._rng.choice((7, 15, 30, 90, 180)))
        return _add_years(effective, 1)

    def _pick_registrar(self) -> str:
        return self._rng.choices(
            _ACTIVE_BUSINESS_USERNAMES, weights=_BUSINESS_REGISTRAR_WEIGHTS
        )[0]

    def _pick_product(self) -> DemoProductSpec:
        return self._rng.choices(
            DEMO_PRODUCTS, weights=[product.weight for product in DEMO_PRODUCTS]
        )[0]

    # ---------- 档案与状态流转 ----------

    def _pick_category(self, index: int) -> FileCategory:
        if index == 0:
            return FileCategory.MAIN_CONTRACT
        return self._rng.choices(
            (FileCategory.ENDORSEMENT, FileCategory.ATTACHMENT, FileCategory.IMAGE),
            weights=(35, 40, 25),
        )[0]

    def _pick_ext(self, category: FileCategory) -> str:
        weights = _EXT_WEIGHTS[category]
        return self._rng.choices([ext for ext, _ in weights], weights=[w for _, w in weights])[0]

    def _contract_name(
        self, product: DemoProductSpec, category: FileCategory, insured_is_org: bool
    ) -> str:
        if category is FileCategory.MAIN_CONTRACT:
            return self._rng.choice(
                (
                    f"{product.name}保险合同",
                    f"{product.name}电子保单",
                    f"{product.name}保险合同及投保单",
                )
            )
        if category is FileCategory.ENDORSEMENT:
            return self._rng.choice(_ENDORSEMENT_NAMES)
        if category is FileCategory.ATTACHMENT:
            return self._rng.choice(_ATTACHMENT_NAMES)
        return self._rng.choice(_ORG_IMAGE_NAMES if insured_is_org else _PERSON_IMAGE_NAMES)

    def _final_status(self, registered_at: datetime) -> ArchiveStatus:
        age_days = (self._now - registered_at).days
        if age_days >= 30:
            return self._rng.choices(
                (
                    ArchiveStatus.ARCHIVED,
                    ArchiveStatus.VOIDED,
                    ArchiveStatus.PENDING_CORRECTION,
                    ArchiveStatus.PENDING_ARCHIVE,
                ),
                weights=(80, 10, 6, 4),
            )[0]
        return self._rng.choices(
            (
                ArchiveStatus.PENDING_ARCHIVE,
                ArchiveStatus.PENDING_CORRECTION,
                ArchiveStatus.ARCHIVED,
                ArchiveStatus.VOIDED,
            ),
            weights=(30, 18, 42, 10),
        )[0]

    def _reason_for(self, action: StatusAction) -> str:
        if action is StatusAction.RETURN_CORRECTION:
            return self._rng.choice(_CORRECTION_REASONS)
        if action is StatusAction.RETURN_TO_PENDING:
            return self._rng.choice(_RETURN_PENDING_REASONS)
        return self._rng.choice(_VOID_REASONS)

    def _status_plan(self, final_status: ArchiveStatus) -> list[StatusAction]:
        r = self._rng.random()
        if final_status is ArchiveStatus.PENDING_ARCHIVE:
            if r < 0.75:
                return []
            if r < 0.90:
                return [StatusAction.RETURN_CORRECTION, StatusAction.RESUBMIT]
            return [StatusAction.ARCHIVE, StatusAction.RETURN_TO_PENDING]
        if final_status is ArchiveStatus.PENDING_CORRECTION:
            if r < 0.12:
                return [
                    StatusAction.ARCHIVE,
                    StatusAction.RETURN_TO_PENDING,
                    StatusAction.RETURN_CORRECTION,
                ]
            return [StatusAction.RETURN_CORRECTION]
        if final_status is ArchiveStatus.ARCHIVED:
            if r < 0.60:
                return [StatusAction.ARCHIVE]
            if r < 0.85:
                return [
                    StatusAction.RETURN_CORRECTION,
                    StatusAction.RESUBMIT,
                    StatusAction.ARCHIVE,
                ]
            return [
                StatusAction.ARCHIVE,
                StatusAction.RETURN_TO_PENDING,
                StatusAction.ARCHIVE,
            ]
        if r < 0.30:
            return [StatusAction.VOID]
        if r < 0.75:
            return [StatusAction.ARCHIVE, StatusAction.VOID]
        if r < 0.90:
            return [
                StatusAction.RETURN_CORRECTION,
                StatusAction.RESUBMIT,
                StatusAction.VOID,
            ]
        return [StatusAction.RETURN_CORRECTION, StatusAction.VOID]

    def _follow_up_operator(self, registrar: str) -> str:
        roll = self._rng.random()
        if roll < 0.60:
            return registrar
        if roll < 0.85:
            choices = [
                username
                for username in _ACTIVE_BUSINESS_USERNAMES
                if username != registrar
            ]
            return self._rng.choice(choices)
        return self._admin_username

    def _build_status_logs(
        self,
        *,
        final_status: ArchiveStatus,
        registrar: str,
        registered_at: datetime,
    ) -> tuple[tuple[DemoStatusLog, ...], datetime | None]:
        plan = self._status_plan(final_status)
        times = self._follow_up_times(registered_at, len(plan))
        logs: list[DemoStatusLog] = [
            DemoStatusLog(
                from_status=None,
                to_status=ArchiveStatus.PENDING_ARCHIVE,
                action=StatusAction.REGISTER,
                reason=None,
                operator_username=registrar,
                created_at=registered_at,
            )
        ]
        current = ArchiveStatus.PENDING_ARCHIVE
        archived_at: datetime | None = None
        for action, created_at in zip(plan, times, strict=True):
            reason = self._reason_for(action) if requires_reason(action) else None
            next_status = transition(current, action)
            logs.append(
                DemoStatusLog(
                    from_status=current,
                    to_status=next_status,
                    action=action,
                    reason=reason,
                    operator_username=self._follow_up_operator(registrar),
                    created_at=created_at,
                )
            )
            if next_status is ArchiveStatus.ARCHIVED:
                archived_at = created_at
            current = next_status
        if current is not final_status:
            raise AssertionError("状态时间线终态与目标状态不一致")
        if final_status is ArchiveStatus.ARCHIVED and archived_at is None:
            raise AssertionError("已归档档案必须存在归档时间")
        if final_status is not ArchiveStatus.ARCHIVED:
            archived_at = None
        return tuple(logs), archived_at

    # ---------- 主流程 ----------

    def _plan_policy_counts(self) -> tuple[list[int], list[int]]:
        """返回每个保单的档案数量与对应月份（0=当前月，23=最早月）。"""
        counts: list[int] = []
        months: list[int] = []
        remaining = self._target
        if self._target >= ARCHIVE_MONTH_WINDOW:
            for months_ago in range(ARCHIVE_MONTH_WINDOW):
                counts.append(1)
                months.append(months_ago)
            remaining -= ARCHIVE_MONTH_WINDOW
        while remaining > 0:
            count = min(
                self._rng.choices((1, 2, 3, 4), weights=(30, 35, 25, 10))[0], remaining
            )
            counts.append(count)
            months.append(
                self._rng.choices(range(ARCHIVE_MONTH_WINDOW), weights=self._month_weights)[0]
            )
            remaining -= count
        return counts, months

    def _create_archive(
        self,
        *,
        policy: DemoPolicy,
        product: DemoProductSpec,
        index: int,
        registrar: str,
        registered_at: datetime,
        insured_is_org: bool,
    ) -> DemoArchive:
        category = self._pick_category(index)
        file_ext = self._pick_ext(category)
        contract_name = self._contract_name(product, category, insured_is_org)
        remark = self._rng.choice(_ARCHIVE_REMARKS) if self._rng.random() < 0.20 else None
        final_status = self._final_status(registered_at)
        logs, archived_at = self._build_status_logs(
            final_status=final_status, registrar=registrar, registered_at=registered_at
        )
        updated_at = logs[-1].created_at
        archive = DemoArchive(
            ref=self._next_archive_ref(),
            policy_ref=policy.ref,
            contract_name=contract_name,
            category=category,
            original_filename=f"{contract_name}.{file_ext}",
            file_ext=file_ext,
            mime_type=CANONICAL_MIME[file_ext],
            remark=remark,
            status=final_status,
            registered_by_username=registrar,
            registered_at=registered_at,
            archived_at=archived_at,
            updated_at=updated_at,
            status_logs=logs,
        )
        self._archives.append(archive)
        self._audits.append(
            DemoAuditEntry(
                username=registrar,
                action=AuditAction.ARCHIVE_UPLOAD,
                resource_type=AuditResourceType.ARCHIVE,
                resource_ref=archive.ref,
                result=AuditResult.SUCCESS,
                detail={"policy_ref": policy.ref, "archive_ref": archive.ref},
                ip_address=self._new_ip(),
                request_id=self._new_request_id(),
                created_at=registered_at,
            )
        )
        for log in logs:
            if log.action is StatusAction.REGISTER:
                continue
            assert log.from_status is not None
            self._audits.append(
                DemoAuditEntry(
                    username=log.operator_username,
                    action=AuditAction.ARCHIVE_STATUS,
                    resource_type=AuditResourceType.ARCHIVE,
                    resource_ref=archive.ref,
                    result=AuditResult.SUCCESS,
                    detail={
                        "from": log.from_status.value,
                        "to": log.to_status.value,
                        "action": log.action.value,
                    },
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=log.created_at,
                )
            )
        return archive

    def _generate_business_records(self) -> None:
        counts, months = self._plan_policy_counts()
        for archive_count, months_ago in zip(counts, months, strict=True):
            product = self._pick_product()
            registrar = self._pick_registrar()
            registered_times = self._registered_times(months_ago, archive_count)
            earliest = registered_times[0]
            created_gap = timedelta(seconds=self._rng.randint(300, 172800))
            policy_created_at = (earliest - created_gap).replace(microsecond=0)

            # 客户：企业财产险被保险人为企业；车险/家财等有少量企业投保人
            if product.code == "PROPERTY":
                policyholder_org = self._rng.random() < 0.80
                insured_org = True
            elif product.code == "AUTO":
                policyholder_org = self._rng.random() < 0.30
                insured_org = policyholder_org if self._rng.random() < 0.85 else (
                    self._rng.random() < 0.50
                )
            elif product.code == "HOME":
                policyholder_org = self._rng.random() < 0.05
                insured_org = policyholder_org
            else:
                policyholder_org = False
                insured_org = False

            if policyholder_org:
                policyholder = self._pick_or_new_org(registrar, policy_created_at)
            else:
                policyholder = self._pick_or_new_person(registrar, policy_created_at)

            if insured_org:
                if policyholder_org and self._rng.random() < 0.70:
                    insured = policyholder
                else:
                    insured = self._pick_or_new_org(registrar, policy_created_at)
            elif (
                not policyholder_org
                and self._rng.random() < 0.45
            ):
                insured = policyholder
            else:
                insured = self._pick_or_new_person(registrar, policy_created_at)

            registered_local_date = (earliest + _LOCAL_OFFSET).date()
            policy_number = self._new_policy_number(product.prefix, registered_local_date)
            effective_date = registered_local_date - timedelta(days=self._rng.randint(1, 30))
            expiry_date = self._policy_term(product.code, effective_date)
            remark = self._rng.choice(_POLICY_REMARKS) if self._rng.random() < 0.15 else None
            policy = DemoPolicy(
                ref=self._next_policy_ref(),
                policy_number=policy_number,
                product_code=product.code,
                policyholder_ref=policyholder.ref,
                insured_ref=insured.ref,
                effective_date=effective_date,
                expiry_date=expiry_date,
                remark=remark,
                created_by_username=registrar,
                created_at=policy_created_at,
            )
            self._policies.append(policy)
            self._audits.append(
                DemoAuditEntry(
                    username=registrar,
                    action=AuditAction.POLICY_REGISTER,
                    resource_type=AuditResourceType.POLICY,
                    resource_ref=policy.ref,
                    result=AuditResult.SUCCESS,
                    detail={"policy_number": policy_number, "product_code": product.code},
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=policy_created_at,
                )
            )

            for index, registered_at in enumerate(registered_times):
                archive_registrar = registrar
                if index > 0 and self._rng.random() < 0.15:
                    others = [
                        username
                        for username in _ACTIVE_BUSINESS_USERNAMES
                        if username != registrar
                    ]
                    archive_registrar = self._rng.choice(others)
                self._create_archive(
                    policy=policy,
                    product=product,
                    index=index,
                    registrar=archive_registrar,
                    registered_at=registered_at,
                    insured_is_org=insured.is_organization,
                )

    def _generate_activity_audits(self) -> None:
        if not self._archives or not self._policies:
            return
        dataset_start = min(policy.created_at for policy in self._policies)
        event_users = self._all_active_usernames
        preview_count = max(1, self._target // 10)
        download_count = max(1, self._target // 20)
        login_count = max(len(event_users), self._target // 10)
        failure_count = max(2, self._target // 200)
        export_count = max(2, self._target // 1000)

        for archive in self._archives:
            if (
                archive.remark is not None
                and archive.updated_at > archive.registered_at
                and self._rng.random() < 0.6
            ):
                self._audits.append(
                    DemoAuditEntry(
                        username=archive.registered_by_username,
                        action=AuditAction.ARCHIVE_UPDATE,
                        resource_type=AuditResourceType.ARCHIVE,
                        resource_ref=archive.ref,
                        result=AuditResult.SUCCESS,
                        detail={"changed": ["remark"]},
                        ip_address=self._new_ip(),
                        request_id=self._new_request_id(),
                        created_at=self._random_between(
                            archive.registered_at, archive.updated_at
                        ),
                    )
                )
        for _ in range(preview_count):
            archive = self._rng.choice(self._archives)
            username = self._rng.choice(event_users)
            self._audits.append(
                DemoAuditEntry(
                    username=username,
                    action=AuditAction.FILE_PREVIEW,
                    resource_type=AuditResourceType.FILE,
                    resource_ref=archive.ref,
                    result=AuditResult.SUCCESS,
                    detail={
                        "archive_ref": archive.ref,
                        "format": archive.file_ext,
                        "converted": archive.file_ext == "ofd",
                    },
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=self._random_between(archive.registered_at, self._now),
                )
            )
        for _ in range(download_count):
            archive = self._rng.choice(self._archives)
            username = self._rng.choice(event_users)
            self._audits.append(
                DemoAuditEntry(
                    username=username,
                    action=AuditAction.FILE_DOWNLOAD,
                    resource_type=AuditResourceType.FILE,
                    resource_ref=archive.ref,
                    result=AuditResult.SUCCESS,
                    detail={"archive_ref": archive.ref, "format": archive.file_ext},
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=self._random_between(archive.registered_at, self._now),
                )
            )
        for _ in range(login_count):
            username = self._rng.choice(event_users)
            self._audits.append(
                DemoAuditEntry(
                    username=username,
                    action=AuditAction.LOGIN_SUCCESS,
                    resource_type=AuditResourceType.AUTH,
                    resource_ref=username,
                    result=AuditResult.SUCCESS,
                    detail=None,
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=self._random_between(dataset_start, self._now),
                )
            )
        for _ in range(failure_count):
            username = self._rng.choice(event_users)
            self._audits.append(
                DemoAuditEntry(
                    username=username,
                    action=AuditAction.LOGIN_FAILURE,
                    resource_type=AuditResourceType.AUTH,
                    resource_ref=username,
                    result=AuditResult.FAILURE,
                    detail={"reason": "AUTH_INVALID_CREDENTIALS"},
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=self._random_between(dataset_start, self._now),
                )
            )
        for _ in range(export_count):
            username = self._rng.choice((self._admin_username, *_ACTIVE_BUSINESS_USERNAMES))
            self._audits.append(
                DemoAuditEntry(
                    username=username,
                    action=AuditAction.STATS_EXPORT,
                    resource_type=AuditResourceType.ARCHIVE,
                    resource_ref=None,
                    result=AuditResult.SUCCESS,
                    detail={"row_count": self._rng.randint(1, 500), "filters": {}},
                    ip_address=self._new_ip(),
                    request_id=self._new_request_id(),
                    created_at=self._random_between(dataset_start, self._now),
                )
            )

    def generate(self) -> DemoDataset:
        self._generate_business_records()
        self._generate_activity_audits()
        return DemoDataset(
            users=DEMO_USERS,
            customers=tuple(self._customers),
            policies=tuple(self._policies),
            archives=tuple(self._archives),
            audits=tuple(self._audits),
        )


def generate_demo_dataset(
    archives_target: int = DEMO_ARCHIVES_DEFAULT,
    *,
    seed: int = DEMO_SEED_DEFAULT,
    now: datetime,
    sources: DemoSourceData,
    admin_username: str = "admin",
) -> DemoDataset:
    """生成完整演示数据集（纯函数；now 可传时区感知或 naive UTC，输出一律 UTC naive）。"""
    generator = _DemoGenerator(
        archives_target=archives_target,
        seed=seed,
        now=now,
        sources=sources,
        admin_username=admin_username,
    )
    return generator.generate()
