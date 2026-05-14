from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple, Union, Dict

# === Base Classes ===
class IRNode: ...
class ExprIR(IRNode): ...
class StmtIR(IRNode): ...

# === Module / Top-Level ===
@dataclass
class ModuleIR(IRNode):
    version: str = "1.0"
    name: str = "<module>"
    imports: List["ImportDeclIR"] = field(default_factory=list)
    decls: List[IRNode] = field(default_factory=list)

@dataclass
class ImportSpecIR(IRNode):
    local: str
    imported: str
    type_only: bool = False

@dataclass
class ImportDeclIR(IRNode):
    source: str
    specs: List[ImportSpecIR] = field(default_factory=list)

# === Functions / Classes ===
@dataclass
class ParamIR(IRNode):
    name: str
    default: Optional[ExprIR] = None
    type: Optional[str] = None

@dataclass
class VarDeclIR(StmtIR):
    name: str
    init: Optional[ExprIR] = None
    mutable: bool = True

@dataclass
class FunctionDeclIR(IRNode):
    name: str
    params: List[ParamIR] = field(default_factory=list)
    body: "BlockIR" = field(default_factory=lambda: BlockIR())
    return_type: Optional[str] = None   # 🔹 Added for typed backends (C/Java/etc.)
    attrs: Dict[str, Any] = field(default_factory=lambda: {"async": False, "static": False, "visibility": "public"})

@dataclass
class ClassDeclIR(IRNode):
    name: str
    superclass: Optional[str] = None
    fields: List[VarDeclIR] = field(default_factory=list)
    methods: List[FunctionDeclIR] = field(default_factory=list)

# === Statements ===
@dataclass
class BlockIR(StmtIR):
    stmts: List[StmtIR] = field(default_factory=list)

@dataclass
class ExprStmtIR(StmtIR):
    expr: ExprIR

@dataclass
class IfIR(StmtIR):
    cond: ExprIR
    then: BlockIR
    else_: Optional[BlockIR] = None

@dataclass
class WhileIR(StmtIR):
    cond: ExprIR
    body: BlockIR

@dataclass
class ForCIR(StmtIR):
    init: StmtIR
    cond: ExprIR
    step: StmtIR
    body: BlockIR

@dataclass
class ReturnIR(StmtIR):
    expr: Optional[ExprIR] = None

@dataclass
class TryIR(StmtIR):
    try_block: BlockIR
    catch_param: Optional[str] = None
    catch_block: Optional[BlockIR] = None
    finally_block: Optional[BlockIR] = None

# === Expressions ===
@dataclass
class IdentIR(ExprIR):
    name: str

@dataclass
class LiteralIR(ExprIR):
    value: Union[str, int, float, bool, None]

@dataclass
class CallIR(ExprIR):
    callee: ExprIR
    args: List[ExprIR] = field(default_factory=list)

@dataclass
class MemberIR(ExprIR):
    obj: ExprIR
    prop: Union[str, ExprIR]
    computed: bool = False

@dataclass
class AssignIR(ExprIR):
    left: ExprIR
    right: ExprIR
    op: str = "="

@dataclass
class BinaryIR(ExprIR):
    left: ExprIR
    op: str
    right: ExprIR

@dataclass
class UpdateIR(ExprIR):
    arg: ExprIR
    op: str = "++"
    prefix: bool = False

@dataclass
class ArrayLitIR(ExprIR):
    elements: List[ExprIR] = field(default_factory=list)

@dataclass
class ObjectLitIR(ExprIR):
    props: List[Tuple[str, ExprIR]] = field(default_factory=list)

@dataclass
class TemplateIR(ExprIR):
    parts: List[Union[str, ExprIR]] = field(default_factory=list)

@dataclass
class NullCoalesceIR(ExprIR):
    left: ExprIR
    right: ExprIR

# === Control Flow ===
@dataclass
class BreakIR(StmtIR): ...
@dataclass
class ContinueIR(StmtIR): ...
@dataclass
class PassIR(StmtIR): ...

# === Lambda / Destructuring ===
@dataclass
class LambdaIR(ExprIR):
    params: List[str] = field(default_factory=list)
    body_expr: ExprIR = field(default_factory=lambda: LiteralIR(None))

@dataclass
class DestructuringIR(StmtIR):
    names: List[str]
    value: ExprIR

# === Switch / Case ===
@dataclass
class CaseIR(IRNode):
    value: ExprIR
    body: BlockIR

@dataclass
class DefaultIR(IRNode):
    body: BlockIR

@dataclass
class SwitchIR(StmtIR):
    cond: ExprIR
    cases: List[Union[CaseIR, DefaultIR]] = field(default_factory=list)

@dataclass
class TernaryIR(ExprIR):
    cond: ExprIR
    iftrue: ExprIR
    iffalse: ExprIR
