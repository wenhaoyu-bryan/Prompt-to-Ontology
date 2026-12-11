"""Prompt-to-Ontology demo and Pet Food reference API.

The reviewed pipeline is the main path; legacy direct-write routes require a
separate local demo opt-in.
"""

import json
import os
import uuid
import hmac
from urllib.parse import urlsplit
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from pydantic import BaseModel, ValidationError
from database import init_db
from neo4j_connector import get_driver
from ontology import (
    build_graph,
    get_graph_data,
    get_node_detail,
    get_impact_analysis,
    highlight_path,
    find_shortest_path_to_product,
    get_all_alert_nodes,
    get_supplier_risk_summary,
)
from agent import run_agent, execute_action
from legacy_data_pipeline import (
    DataValidator,
    import_objects,
    parse_csv,
    normalize_field_names,
)
from ontology_registry import OntologyRegistry
from schema_drafts import (
    delete_schema_draft,
    load_schema_drafts,
    save_schema_draft,
    validate_schema_draft,
)
from domain_config import list_domains, get_domain_config, get_default_domain

app = FastAPI(
    title="Prompt-to-Ontology",
    version=(Path(__file__).resolve().parents[1] / "VERSION").read_text().strip(),
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def is_model_route(path):
    return path in {"/api/llm", "/api/llm-config"} or path.startswith("/api/llm/")


@app.exception_handler(RequestValidationError)
async def model_validation_error(request, exc):
    if is_model_route(request.url.path):
        return JSONResponse(status_code=422, content={"detail": "Invalid model configuration request"})
    return await request_validation_exception_handler(request, exc)


@app.middleware("http")
async def protect_model_routes(request, call_next):
    if is_model_route(request.url.path):
        origin = request.headers.get("origin")
        if origin:
            allowed = {
                v.strip()
                for v in os.getenv("MODEL_CONFIG_ALLOWED_ORIGINS", "").split(",")
                if v.strip()
            }
            try:
                parsed = urlsplit(origin)
                loopback = (
                    parsed.scheme == "http"
                    and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                    and parsed.username is None
                    and parsed.password is None
                    and not parsed.path
                    and not parsed.query
                    and not parsed.fragment
                    and parsed.port != 0
                )
            except ValueError:
                loopback = False
            if origin not in allowed and not loopback:
                return JSONResponse(
                    status_code=403, content={"detail": "Origin is not allowed"}
                )
        token = os.getenv("MODEL_CONFIG_TOKEN", "")
        if (
            token
            and request.method != "OPTIONS"
            and not hmac.compare_digest(
                request.headers.get("authorization", "").encode(),
                f"Bearer {token}".encode(),
            )
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Model configuration authorization required"},
            )
    return await call_next(request)


def legacy_demo_writes_enabled() -> bool:
    return os.getenv("ENABLE_LEGACY_DEMO_WRITES", "false").lower() == "true"


def require_legacy_demo_writes() -> None:
    """Keep direct-write demo APIs closed unless the operator opts in locally.

    This is a demo safety switch, not authentication or approval. The reviewed
    import path has separate endpoints below.
    """
    if not legacy_demo_writes_enabled():
        raise HTTPException(
            status_code=403,
            detail="Direct demo writes are disabled. Use Import Plan + Review Queue, or explicitly enable ENABLE_LEGACY_DEMO_WRITES for a local demo.",
        )


def _auto_import_pet_food(driver):
    """启动时自动导入 Pet Food sample data。"""
    from pathlib import Path
    from domain.petfood_transformer import transform
    from rule_engine import RuleEngine
    from constraint_validator import validate_payload
    from petfood_neo4j import ensure_constraints, write_graph_payload

    sample_dir = Path(__file__).resolve().parent.parent / "sample-data" / "pet-food"
    if not sample_dir.exists():
        print("⚠ sample-data/pet-food 目录不存在，跳过自动导入")
        return

    ensure_constraints(driver)
    payload = transform(sample_dir)
    registry = OntologyRegistry("pet_food")
    engine = RuleEngine(registry)
    payload = engine.apply_rules(payload)

    # 校验
    vr = validate_payload(registry, payload)
    if not vr["valid"]:
        print(f"⚠ Constraint validation failed ({vr['summary']['error_count']} errors), skipping import")
        for e in vr["errors"][:5]:
            print(f"  ❌ {e}")
        return
    if vr["warnings"]:
        print(f"⚠ {vr['summary']['warning_count']} validation warnings")
        for w in vr["warnings"][:5]:
            print(f"  ⚠ {w}")

    result = write_graph_payload(payload, driver)
    print(f"✅ Pet Food 导入完成：{result['nodes_created']} 节点, {result['edges_created']} 边")


@app.on_event("startup")
def startup():
    # 1. 初始化 SQLite 种子数据 (供迁移脚本使用)
    init_db()
    from database import init_ontology_schema_table
    init_ontology_schema_table()

    # 2. 验证 Neo4j 连接
    driver = get_driver()
    driver.verify_connectivity()

    # 3. 从 domain config 读取默认 domain 配置
    domain = get_default_domain()
    config = get_domain_config(domain)
    primary_type = config["primary_object_type"]
    dataset = config["dataset"]

    # 4. 自动导入默认 domain sample data（如果还没有数据）
    auto_seed = os.environ.get("AUTO_SEED_DEMO_DATA", "true").lower() == "true"
    with driver.session() as session:
        count = session.run(
            f"MATCH (n:`{primary_type}`) RETURN count(n) AS c"
        ).single()["c"]
    if count == 0 and auto_seed:
        print(f"⏳ 自动导入 {config['label']} Demo 数据...")
        if domain == "pet_food":
            _auto_import_pet_food(driver)
    elif count == 0 and not auto_seed:
        print(f"ℹ AUTO_SEED_DEMO_DATA=false，跳过自动导入。从 Clean Build Mode 开始。")
    else:
        print(f"✅ {config['label']} 数据已就绪：{count} 个实例")

    # 5. 构建 NetworkX 内存图
    build_graph(dataset)
    print(f"✅ 系统初始化完成：{config['label']} 图谱已构建。")


# ---- 请求体模型 ----
class ChatRequest(BaseModel):
    node_id: str
    context: dict | None = None


class ActionRequest(BaseModel):
    action_name: str
    params: dict


class PathRequest(BaseModel):
    from_id: str
    to_id: str


class MultiNodeRequest(BaseModel):
    node_ids: list[str]


# ---- API 端点 ----


@app.get("/api/health")
def api_health():
    neo4j_status = "disconnected"
    try:
        from neo4j_connector import get_driver
        driver = get_driver()
        with driver.session() as session:
            session.run("RETURN 1").single()
        neo4j_status = "connected"
    except Exception:
        pass
    return {
        "status": "ok",
        "service": "backend",
        "neo4j": neo4j_status,
        "version": f"v{app.version}",
    }


@app.get("/api/domains")
def api_list_domains():
    """List all registered domains."""
    return list_domains()


@app.get("/api/domains/default")
def api_default_domain():
    """Return the default domain config."""
    key = get_default_domain()
    cfg = get_domain_config(key)
    return {"key": cfg["key"], "label": cfg["label"]}


@app.get("/api/datasets")
def api_list_datasets():
    """列出所有数据集"""
    from neo4j_connector import list_datasets
    return list_datasets()


@app.post("/api/dataset/clear", dependencies=[Depends(require_legacy_demo_writes)])
def api_clear_dataset(request: dict):
    """清空指定数据集的数据"""
    dataset = request.get("dataset", "")
    if not dataset:
        raise HTTPException(400, "需要指定 dataset")
    if dataset in ("demo", "legacy"):
        raise HTTPException(403, "内置数据集不可删除")
    driver = get_driver()
    with driver.session() as session:
        if dataset == "all":
            session.run("MATCH (n) DETACH DELETE n")
        elif dataset == "legacy":
            session.run("MATCH (n) WHERE n.dataset IS NULL DETACH DELETE n")
        else:
            session.run("MATCH (n {dataset: $ds}) DETACH DELETE n", ds=dataset)
    refresh_graph()
    return {"status": "ok", "cleared": dataset}


@app.get("/api/llm-config")
def api_llm_config_legacy():
    """Legacy endpoint — redirects to /api/llm/config"""
    from llm_config_manager import get_active_status
    return get_active_status()


@app.get("/api/llm/config")
def api_llm_get_config():
    """Return masked LLM config status."""
    from llm_config_manager import get_active_status
    return get_active_status()


class LLMConfigRequest(BaseModel):
    provider: str
    api_key: str
    model: str
    base_url: str = ""


@app.post("/api/llm/config")
def api_llm_set_config(req: LLMConfigRequest):
    """Save runtime LLM config. Key stored in memory only."""
    from llm_config_manager import set_runtime_llm_config
    try:
        result = set_runtime_llm_config(req.model_dump())
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/llm/config")
def api_llm_delete_config():
    """Clear runtime LLM config."""
    from llm_config_manager import clear_runtime_llm_config
    return clear_runtime_llm_config()


class LLMTestRequest(BaseModel):
    provider: str = ""
    api_key: str = ""
    model: str = ""
    base_url: str = ""


@app.post("/api/llm/test")
def api_llm_test(req: LLMTestRequest | None = None):
    """Test LLM connection."""
    from llm_config_manager import test_llm_connection
    config = req.model_dump() if req and req.api_key else None
    result = test_llm_connection(config)
    return result


class ModelConnectionRequest(BaseModel):
    name: str
    provider: str
    model: str
    base_url: str = ""
    api_key: str = ""


class ModelConnectionTestRequest(BaseModel):
    id: str | None = None
    name: str = ""
    provider: str = ""
    model: str = ""
    base_url: str = ""
    api_key: str = ""


class ModelBindingsRequest(BaseModel):
    build: str | None
    query: str | None


class ModelBindingsPatch(BaseModel):
    model_config = {"extra": "forbid"}
    build: str | None = None
    query: str | None = None


def _model_registry_call(fn, *args):
    try:
        return fn(*args)
    except KeyError:
        raise HTTPException(404, "Connection not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/llm/connections")
def api_model_connections():
    from llm_config_manager import connections_snapshot

    return _model_registry_call(connections_snapshot)


@app.post("/api/llm/connections/test")
def api_model_connection_test(req: ModelConnectionTestRequest):
    from llm_config_manager import test_connection_draft

    return _model_registry_call(test_connection_draft, req.model_dump())


@app.post("/api/llm/connections")
def api_model_connection_create(req: ModelConnectionRequest):
    from llm_config_manager import save_connection

    return _model_registry_call(save_connection, req.model_dump())


@app.put("/api/llm/connections/{ident}")
def api_model_connection_update(ident: str, req: ModelConnectionRequest):
    from llm_config_manager import save_connection

    return _model_registry_call(save_connection, req.model_dump(), ident)


@app.delete("/api/llm/connections/{ident}")
def api_model_connection_delete(ident: str):
    from llm_config_manager import delete_connection

    return _model_registry_call(delete_connection, ident)


@app.put("/api/llm/bindings")
def api_model_bindings(req: ModelBindingsRequest):
    from llm_config_manager import set_bindings

    return _model_registry_call(set_bindings, req.model_dump())


@app.patch("/api/llm/bindings")
def api_update_model_bindings(req: ModelBindingsPatch):
    from llm_config_manager import set_bindings

    return _model_registry_call(set_bindings, req.model_dump(exclude_unset=True))


@app.get("/api/graph")
def api_get_graph(dataset: str | None = None):
    """返回 {nodes, links} 供 D3 渲染，支持 ?dataset=xxx 过滤"""
    return get_graph_data(dataset)


@app.get("/api/node/{node_id}")
def api_get_node(node_id: str):
    """返回特定实体的完整属性和拓扑关联（Object 360° 视图）"""
    detail = get_node_detail(node_id)
    if detail is None:
        return {"error": f"节点 {node_id} 未找到"}
    return detail


@app.post("/api/chat")
def api_chat(req: ChatRequest):
    """
    触发智能体推理闭环。
    根据节点类型自动分流到不同的分析链。
    返回结构化推理日志 + 决策信息（含 HITL 审批标记）。
    """
    result = run_agent(req.node_id, req.context)
    return result


@app.post("/api/action", dependencies=[Depends(require_legacy_demo_writes)])
def api_action(req: ActionRequest):
    """Legacy direct action write; the demo flag does not prove approval."""
    result = execute_action(req.action_name, req.params)
    return result


@app.get("/api/impact-analysis/{node_id}")
def api_impact_analysis(node_id: str, depth: int = 3):
    """影响分析：找出从某节点出发的下游受影响范围"""
    return get_impact_analysis(node_id, depth)


@app.get("/api/blast-radius/{node_id}")
def api_blast_radius_legacy(node_id: str, depth: int = 3):
    """已废弃 → /api/impact-analysis/"""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url=f"/api/impact-analysis/{node_id}?depth={depth}", status_code=301)


@app.get("/api/highlight-path/{node_id}")
def api_highlight_path(node_id: str):
    """路径高亮：返回某节点的上下游节点 ID 集合"""
    return highlight_path(node_id)


@app.post("/api/shortest-path")
def api_shortest_path(req: PathRequest):
    """查找从 A 到 B 的最短路径"""
    return find_shortest_path_to_product(req.from_id, req.to_id)


@app.get("/api/alerts")
def api_alerts():
    """返回所有处于告警状态的节点"""
    return get_all_alert_nodes()


@app.get("/api/supplier-risk-summary")
def api_supplier_risk_summary():
    """供应商风险概览（按风险排序）"""
    return get_supplier_risk_summary()


@app.post("/api/multi-node-analyze")
def api_multi_node_analyze(req: MultiNodeRequest):
    """多节点联合分析：同时触发多个节点的智能体推理"""
    results = []
    for nid in req.node_ids:
        result = run_agent(nid)
        results.append(result)
    return {"results": results}


# =====================================================
# 数据导入 API
# =====================================================


@app.post("/api/data/import/preview")
async def api_preview_import(file: UploadFile = File(...)):
    """预览导入：解析 + 校验，不写入。返回前 10 行 + 校验结果"""
    if not (file.filename.endswith('.csv') or file.filename.endswith('.json')):
        raise HTTPException(400, "仅支持 CSV 和 JSON 格式")

    content = await file.read()
    if file.filename.endswith('.csv'):
        rows = parse_csv(content)
    else:
        rows = json.loads(content)

    # 尝试推断对象类型 (从文件名或字段猜测)
    object_type = _guess_object_type(file.filename, rows)

    rows = normalize_field_names(rows, object_type)
    validator = DataValidator()
    result = validator.validate(object_type, rows)

    return {
        "filename": file.filename,
        "object_type": object_type,
        "total_rows": len(rows),
        "preview": rows[:10],
        "valid_count": len(result["valid"]),
        "error_count": len(result["errors"]),
        "errors": result["errors"],
    }


@app.post("/api/data/import/{object_type}", dependencies=[Depends(require_legacy_demo_writes)])
async def api_import_data(object_type: str, file: UploadFile = File(...)):
    """导入数据到 Neo4j"""
    if not (file.filename.endswith('.csv') or file.filename.endswith('.json')):
        raise HTTPException(400, "仅支持 CSV 和 JSON 格式")

    content = await file.read()
    if file.filename.endswith('.csv'):
        rows = parse_csv(content)
    else:
        rows = json.loads(content)

    rows = normalize_field_names(rows, object_type)
    validator = DataValidator()
    result = validator.validate(object_type, rows)

    # 即使有校验错误，仍导入有效行
    import_result = {"imported": 0, "failed": 0, "errors": []}
    if result["valid"]:
        import_result = import_objects(object_type, result["valid"])

    import_result["status"] = "success" if import_result.get("imported", 0) > 0 else (
        "validation_failed" if result["errors"] else "failed"
    )
    import_result["total_rows"] = len(rows)
    import_result["valid_count"] = len(result["valid"])
    import_result["error_count"] = len(result["errors"])
    import_result["validation_errors"] = result["errors"]
    return import_result


@app.get("/api/data/export/{object_type}")
async def api_export_data(object_type: str):
    """导出 Neo4j 数据为 JSON"""
    table_map = {
        "raw-materials": "RawMaterial", "components": "Component",
        "final-products": "FinalProduct", "suppliers": "Supplier",
        "factories": "Factory",
    }

    try:
        driver = get_driver()
        if object_type == "links":
            with driver.session() as session:
                result = session.run("""
                    MATCH (a)-[r]->(b)
                    RETURN a.id AS source_id, b.id AS target_id,
                           type(r) AS link_type, r.label AS label
                """)
                rows = [r.data() for r in result]
        else:
            label = table_map.get(object_type, object_type)
            with driver.session() as session:
                result = session.run(f"MATCH (n:`{label}`) RETURN n")
                rows = [dict(r["n"]) for r in result]

        return {"object_type": object_type, "count": len(rows), "data": rows}
    except Exception as e:
        raise HTTPException(500, f"导出失败: {e}")


# =====================================================
# 通用导入端点 (Phase 5.4 — 两个 CSV 导入任意行业)
# =====================================================


@app.post("/api/data/import/nodes", dependencies=[Depends(require_legacy_demo_writes)])
async def api_import_nodes(file: UploadFile = File(...)):
    """通用节点导入：Node_ID + Node_Label + Node_Type + 任意属性列"""
    if not file.filename.endswith('.csv'):
        raise HTTPException(400, "仅支持 CSV 格式")

    content = await file.read()
    rows = parse_csv(content)

    if not rows:
        raise HTTPException(400, "CSV 为空")

    imported = 0
    errors = []

    try:
        driver = get_driver()
        with driver.session() as session:
            for i, row in enumerate(rows):
                try:
                    node_id = row.pop('Node_ID', row.pop('id', row.pop('SAP_ID', None)))
                    node_name = row.pop('Node_Label', row.pop('name', row.pop('Name', node_id)))
                    node_type = row.pop('Node_Type', row.pop('type', row.pop('Type', 'Entity')))

                    if not node_id:
                        errors.append({"row": i + 1, "msg": "缺少 Node_ID"})
                        continue

                    # 清理属性名：去空格、替换特殊字符
                    props = {}
                    for k, v in row.items():
                        if v is None or v == '':
                            continue
                        clean_key = k.strip().replace(' ', '_').replace('-', '_')
                        try:
                            v = float(v)
                        except ValueError:
                            pass
                        props[clean_key] = v

                    # MERGE 节点
                    props_str = ", ".join(f"n.`{k}` = ${k}" for k in props.keys())
                    set_clause = f"SET {props_str}" if props_str else ""
                    session.run(
                        f"MERGE (n:`{node_type}` {{id: $id}}) SET n.name = $name {', ' + set_clause if set_clause else ''}",
                        id=node_id, name=node_name, **props,
                    )
                    imported += 1
                except Exception as e:
                    errors.append({"row": i + 1, "msg": str(e)})
    except Exception as e:
        return {"status": "error", "imported": 0, "errors": [{"msg": str(e)}]}

    from ontology import refresh_graph
    if imported > 0:
        refresh_graph()

    return {"status": "success" if imported > 0 else "failed", "imported": imported, "errors": errors}


@app.post("/api/data/import/edges", dependencies=[Depends(require_legacy_demo_writes)])
async def api_import_edges(file: UploadFile = File(...)):
    """通用关系导入：Source_Node_ID + Target_Node_ID + Relationship_Type + 任意属性"""
    if not file.filename.endswith('.csv'):
        raise HTTPException(400, "仅支持 CSV 格式")

    content = await file.read()
    rows = parse_csv(content)

    if not rows:
        raise HTTPException(400, "CSV 为空")

    imported = 0
    errors = []

    try:
        driver = get_driver()
        with driver.session() as session:
            for i, row in enumerate(rows):
                try:
                    source = row.pop('Source_Node_ID', row.pop('source_id', None))
                    target = row.pop('Target_Node_ID', row.pop('target_id', None))
                    rel_type = row.pop('Relationship_Type', row.pop('link_type', row.pop('type', None)))

                    if not source or not target or not rel_type:
                        errors.append({"row": i + 1, "msg": "缺少 Source_Node_ID / Target_Node_ID / Relationship_Type"})
                        continue

                    # 清理属性
                    props = {}
                    for k, v in row.items():
                        if v is None or v == '':
                            continue
                        clean_key = k.strip().replace(' ', '_').replace('-', '_')
                        try:
                            v = float(v)
                        except ValueError:
                            pass
                        props[clean_key] = v

                    # 动态属性
                    props_str = ", ".join(f"r.`{k}` = ${k}" for k in props.keys())
                    set_clause = f"SET {props_str}" if props_str else ""

                    session.run(f"""
                        MATCH (a {{id: $source}})
                        MATCH (b {{id: $target}})
                        MERGE (a)-[r:`{rel_type}`]->(b)
                        {set_clause}
                    """, source=source, target=target, **props)
                    imported += 1
                except Exception as e:
                    errors.append({"row": i + 1, "msg": str(e)})
    except Exception as e:
        return {"status": "error", "imported": 0, "errors": [{"msg": str(e)}]}

    from ontology import refresh_graph
    if imported > 0:
        refresh_graph()

    return {"status": "success" if imported > 0 else "failed", "imported": imported, "errors": errors}


def _guess_object_type(filename: str, rows: list[dict]) -> str:
    """从文件名或字段推断对象类型"""
    name = filename.lower()
    if "raw" in name or "material" in name: return "raw-materials"
    if "component" in name or "零件" in name: return "components"
    if "product" in name or "产品" in name or "final" in name: return "final-products"
    if "supplier" in name or "供应商" in name: return "suppliers"
    if "factor" in name or "工厂" in name: return "factories"
    if "link" in name or "relation" in name or "边" in name: return "links"

    # 从字段猜测
    if rows:
        first = rows[0]
        if "risk_level" in first or "riskLevel" in first or "准时率" in first:
            return "suppliers"
        if "link_type" in first or "source_id" in first:
            return "links"

    return "raw-materials"


# =====================================================
# 数据流水线 API (Phase 6)
# =====================================================


@app.post("/api/pipeline/infer-schema")
async def api_infer_schema(request: dict):
    """AI 推断 CSV 数据的本体映射关系（单表兼容）"""
    from llm_client import infer_schema

    filename = request.get("filename", "")
    headers = request.get("headers", [])
    rows = request.get("rows", [])

    if not headers:
        raise HTTPException(400, "缺少 headers")

    result = infer_schema(filename, headers, rows)
    return result


class TableMeta(BaseModel):
    """一张表的元数据"""
    filename: str
    tableDescription: str = ""
    fields: list[dict] = []
    sampleRows: list[dict] = []


class MultiInferRequest(BaseModel):
    """多表联合推断请求"""
    tables: list[TableMeta]


@app.post("/api/pipeline/infer-schema-multi")
async def api_infer_schema_multi(req: MultiInferRequest):
    """多表联合推断：分析所有表的元数据，输出全局 MappingSchema"""
    from llm_client import infer_schema_multi

    if not req.tables:
        raise HTTPException(400, "至少需要一张表")

    result = infer_schema_multi([t.dict() for t in req.tables])
    return result


class TableImportData(BaseModel):
    """一张表的导入数据"""
    filename: str
    nodeType: str
    idColumn: str
    nameColumn: str = ""
    properties: list[dict] = []
    rows: list[dict] = []


class MultiBatchImportRequest(BaseModel):
    """多表批量导入请求"""
    tables: list[TableImportData] = []
    relationships: list[dict] = []
    dataset: str = "default"


@app.post("/api/pipeline/batch-import", dependencies=[Depends(require_legacy_demo_writes)])
async def api_batch_import(req: MultiBatchImportRequest):
    """多表 UNWIND 批量导入"""
    from legacy_data_pipeline import batch_import_nodes as _batch_nodes, batch_import_edges_multi
    from ontology import refresh_graph

    results = {"nodes": {}, "edges": {}, "total_imported": 0, "total_duration_ms": 0}

    # 1. 先导入所有节点
    for table in req.tables:
        mapping = {
            "idColumn": table.idColumn,
            "nameColumn": table.nameColumn or table.idColumn,
            "properties": table.properties,
        }
        r = _batch_nodes(table.nodeType, table.rows, mapping, dataset=req.dataset)
        results["nodes"][table.nodeType] = r
        results["total_imported"] += r["imported"]
        results["total_duration_ms"] += r["duration_ms"]

    # 2. 再导入所有关系（节点必须先存在）
    for rel in req.relationships:
        from_table = next((t for t in req.tables if t.filename == rel.get("fromTable")), None)
        to_table = next((t for t in req.tables if t.filename == rel.get("toTable")), None)
        if not from_table or not to_table:
            continue

        r = batch_import_edges_multi(
            from_rows=from_table.rows,
            from_id_col=rel["fromColumn"],
            to_id_col=rel["toColumn"],
            rel_type=rel["relationshipType"],
            label=rel.get("label", ""),
            dataset=req.dataset,
        )
        key = f"{from_table.nodeType}->{to_table.nodeType}"
        results["edges"][key] = r
        results["total_imported"] += r["imported"]
        results["total_duration_ms"] += r["duration_ms"]

    refresh_graph()
    results["status"] = "success"
    return results


# =====================================================
# 本体 Schema API (Phase 8)
# =====================================================


@app.get("/api/ontology/schema")
def api_ontology_schema(dataset: str | None = None):
    """从 Neo4j 数据自动提取本体 Schema"""
    driver = get_driver()
    schema: dict = {"classes": [], "relationships": [], "stats": {}}

    with driver.session() as session:
        ds_filter = "WHERE n.dataset = $ds" if dataset and dataset != "all" else ""
        ds_params: dict = {"ds": dataset} if dataset and dataset != "all" else {}

        # 1. 提取所有类（Label）及其属性统计
        labels_result = session.run("CALL db.labels()")
        labels = [r["label"] for r in labels_result]

        for label in labels:
            count = session.run(
                f"MATCH (n:`{label}`) {ds_filter} RETURN count(n) AS cnt",
                **ds_params
            ).single()["cnt"]
            if count == 0:
                continue

            sample = session.run(
                f"MATCH (n:`{label}`) {ds_filter} RETURN n LIMIT 100",
                **ds_params
            )

            prop_stats: dict = {}
            for record in sample:
                node = dict(record["n"])
                for key, value in node.items():
                    if key in ("id", "name", "dataset", "label"):
                        continue
                    if key not in prop_stats:
                        prop_stats[key] = {"types": set(), "count": 0, "samples": [], "null_count": 0}
                    prop_stats[key]["count"] += 1
                    if value is not None:
                        prop_stats[key]["types"].add(type(value).__name__)
                        if len(prop_stats[key]["samples"]) < 3:
                            prop_stats[key]["samples"].append(str(value)[:50])

            properties = []
            for prop_name, stats in prop_stats.items():
                main_type = "string"
                types = stats["types"]
                if "float" in types or "int" in types:
                    main_type = "number"
                elif "bool" in types:
                    main_type = "boolean"
                properties.append({
                    "name": prop_name,
                    "type": main_type,
                    "coverage": round(stats["count"] / count * 100, 1) if count > 0 else 0,
                    "samples": stats["samples"],
                })
            properties.sort(key=lambda p: -p["coverage"])

            schema["classes"].append({
                "name": label,
                "count": count,
                "properties": properties,
                "dataset": dataset or "all",
            })

        # 2. 提取所有关系类型
        rel_types_result = session.run("CALL db.relationshipTypes()")
        rel_types = [r["relationshipType"] for r in rel_types_result]

        for rel_type in rel_types:
            pattern = session.run(f"""
                MATCH (a)-[r:`{rel_type}`]->(b)
                WITH labels(a)[0] AS fromLabel, labels(b)[0] AS toLabel, count(r) AS cnt
                RETURN fromLabel, toLabel, cnt
                ORDER BY cnt DESC
            """)

            patterns = []
            total_count = 0
            for p in pattern:
                patterns.append({"from": p["fromLabel"], "to": p["toLabel"], "count": p["cnt"]})
                total_count += p["cnt"]

            if total_count == 0:
                continue

            cardinality = "N:M"
            if len(patterns) == 1:
                from_distinct = session.run(
                    f"MATCH (a)-[r:`{rel_type}`]->(b) RETURN count(DISTINCT a.id) AS cnt"
                ).single()["cnt"]
                to_distinct = session.run(
                    f"MATCH (a)-[r:`{rel_type}`]->(b) RETURN count(DISTINCT b.id) AS cnt"
                ).single()["cnt"]
                if from_distinct == total_count and to_distinct < total_count:
                    cardinality = "1:N"
                elif to_distinct == total_count and from_distinct < total_count:
                    cardinality = "N:1"
                elif from_distinct == total_count and to_distinct == total_count:
                    cardinality = "1:1"

            schema["relationships"].append({
                "type": rel_type,
                "count": total_count,
                "patterns": patterns,
                "cardinality": cardinality,
            })

        # 3. 全局统计
        total_nodes = session.run("MATCH (n) RETURN count(n) AS cnt").single()["cnt"]
        total_rels = session.run("MATCH ()-[r]->() RETURN count(r) AS cnt").single()["cnt"]
        schema["stats"] = {
            "totalNodes": total_nodes,
            "totalRelationships": total_rels,
            "classCount": len(schema["classes"]),
            "relationshipTypeCount": len(schema["relationships"]),
        }

    return schema


@app.get("/api/ontology/{domain}/schema")
def api_ontology_domain_schema(domain: str):
    """从 YAML 配置加载指定 domain 的完整 ontology schema"""
    try:
        registry = OntologyRegistry(domain=domain)
        schema_data = registry.get_schema()

        # Augment with Ontology Kernel v2 metadata
        try:
            from ontology_kernel import load_ontology_schema, get_schema_summary
            from pathlib import Path
            ontology_path = str(Path(__file__).resolve().parent.parent / "ontology" / domain)
            kernel_schema = load_ontology_schema(domain, ontology_path)
            summary = get_schema_summary(kernel_schema)
            schema_data["schema_version"] = summary["schema_version"]
            schema_data["schema_hash"] = summary["schema_hash"]
            schema_data["normalized_summary"] = summary
        except Exception:
            pass  # Kernel is optional — don't break existing behavior

        schema_data["drafts"] = load_schema_drafts(domain)
        return schema_data
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Failed to load ontology for domain '{domain}': {e}")


class SchemaDraftRequest(BaseModel):
    definition: dict


def _editable_schema(domain: str) -> dict:
    if domain != "pet_food":
        raise HTTPException(404, "Only the Pet Food reference schema supports local drafts")
    return OntologyRegistry(domain=domain).get_schema()


@app.put("/api/ontology/{domain}/drafts/{category}/{name}")
def api_save_schema_draft(domain: str, category: str, name: str, request: SchemaDraftRequest):
    """Save a local definition draft without changing checked-in YAML or graph data."""
    schema = _editable_schema(domain)
    try:
        validate_schema_draft(schema, category, name, request.definition)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc
    save_schema_draft(domain, category, name, request.definition)
    return {"status": "draft", "category": category, "name": name, "definition": request.definition}


@app.delete("/api/ontology/{domain}/drafts/{category}/{name}")
def api_delete_schema_draft(domain: str, category: str, name: str):
    schema = _editable_schema(domain)
    if category not in {"objectTypes", "linkTypes", "rules", "actionTypes", "metrics"} or name not in schema[category]:
        raise HTTPException(404, "Unknown ontology definition")
    delete_schema_draft(domain, category, name)
    return {"status": "discarded", "category": category, "name": name}


@app.get("/api/ontology/violations")
def api_ontology_violations(dataset: str | None = None):
    """检查数据中的约束违反"""
    from database import get_constraints

    constraints = get_constraints()
    if not constraints:
        return {"violations": [], "checked": 0}

    driver = get_driver()
    violations = []

    with driver.session() as session:
        for c in constraints:
            if c["constraint_type"] == "required":
                result = session.run(
                    f"MATCH (n:`{c['class_name']}`) "
                    f"WHERE n.{c['property_name']} IS NULL OR n.{c['property_name']} = '' "
                    f"RETURN n.id AS id, n.name AS name LIMIT 20"
                )
                for r in result:
                    violations.append({
                        "class": c["class_name"],
                        "nodeId": r["id"],
                        "nodeName": r["name"],
                        "constraint": c["rule"],
                        "message": c["message"] or f"缺少必填属性 {c['property_name']}",
                    })

            elif c["constraint_type"] == "range":
                result = session.run(
                    f"MATCH (n:`{c['class_name']}`) "
                    f"WHERE NOT (n.{c['property_name']} {c['rule']}) "
                    f"RETURN n.id AS id, n.name AS name, n.{c['property_name']} AS val LIMIT 20"
                )
                for r in result:
                    violations.append({
                        "class": c["class_name"],
                        "nodeId": r["id"],
                        "nodeName": r["name"],
                        "value": r["val"],
                        "constraint": c["rule"],
                        "message": c["message"] or f"{c['property_name']} 违反约束: {c['rule']}",
                    })

    return {"violations": violations, "checked": len(constraints)}


@app.get("/api/ontology/constraints")
def api_get_constraints(class_name: str | None = None):
    from database import get_constraints
    return get_constraints(class_name)


@app.post("/api/ontology/constraints", dependencies=[Depends(require_legacy_demo_writes)])
def api_add_constraint(req: dict):
    from database import add_constraint
    add_constraint(
        req["className"], req["constraintType"],
        req.get("propertyName", ""), req["rule"], req.get("message", "")
    )
    return {"status": "ok"}


@app.delete("/api/ontology/constraints/{constraint_id}", dependencies=[Depends(require_legacy_demo_writes)])
def api_delete_constraint(constraint_id: int):
    from database import delete_constraint
    delete_constraint(constraint_id)
    return {"status": "ok"}


# =====================================================
# Pet Food Ontology API (Phase 4-6)
# =====================================================


@app.post("/api/pet-food/import-sample", dependencies=[Depends(require_legacy_demo_writes)])
@app.post("/api/pet-food/demo/reset-and-import", dependencies=[Depends(require_legacy_demo_writes)])
def api_pet_food_import_sample():
    """
    一键导入 Pet Food sample data:
    清除旧数据 → 读取 CSV → transform → apply rules → 写入 Neo4j
    """
    from pathlib import Path
    from domain.petfood_transformer import transform, summarize
    from rule_engine import RuleEngine
    from petfood_neo4j import ensure_constraints, clear_pet_food_data, write_graph_payload

    sample_dir = Path(__file__).resolve().parent.parent / "sample-data" / "pet-food"
    if not sample_dir.exists():
        raise HTTPException(404, f"Sample data directory not found: {sample_dir}")

    driver = get_driver()

    try:
        # 1. 确保约束存在
        ensure_constraints(driver)

        # 2. 清除旧的 pet_food 数据
        clear_pet_food_data(driver)

        # 3. Transform CSV → graph payload
        payload = transform(sample_dir)

        # 4. Apply rules → 生成 TRIGGERS_RISK 边
        registry = OntologyRegistry("pet_food")
        engine = RuleEngine(registry)
        payload = engine.apply_rules(payload)

        # 4.5 校验
        from constraint_validator import validate_payload
        vr = validate_payload(registry, payload)
        if not vr["valid"]:
            return {
                "status": "validation_failed",
                "errors": vr["errors"],
                "warnings": vr["warnings"],
                "summary": vr["summary"],
            }

        # 5. 写入 Neo4j
        result = write_graph_payload(payload, driver)

        # 6. 刷新内存图谱
        from ontology import refresh_graph
        refresh_graph()

        # 7. 统计
        stats = summarize(payload)
        trigger_count = len([e for e in payload["edges"] if e["type"] == "TRIGGERS_RISK"])

        resp = {
            "status": "success",
            "nodes_created_or_merged": result["nodes_created"],
            "edges_created_or_merged": result["edges_created"],
            "label_counts": result["label_counts"],
            "relationship_counts": result["relationship_counts"],
            "triggered_risk_count": trigger_count,
            "validation_warnings": vr["warnings"],
            "sample_questions": [
                "这款猫粮为什么有风险？",
                "哪些产品含 chicken？",
                "哪些猫粮没有 taurine？",
                "哪些 senior cat 产品磷含量较高？",
                "帮我比较两款猫粮的风险差异。",
            ],
        }
        return resp
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Pet food import failed: {e}")


@app.get("/api/pet-food/products/{product_id}/risk-explanation")
def api_pet_food_risk_explanation(product_id: str):
    """
    查询某 PetFoodProduct 的完整风险解释。
    返回：产品信息、品牌、成分列表、触发的风险规则详情。
    """
    driver = get_driver()

    with driver.session() as session:
        # 1. 查询产品节点
        product_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid}) RETURN p",
            pid=product_id,
        )
        product_record = product_result.single()
        if not product_record:
            raise HTTPException(404, f"Product '{product_id}' not found")
        product = dict(product_record["p"])

        # 2. 查询品牌
        brand_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid})-[:MADE_BY]->(b:Brand) RETURN b",
            pid=product_id,
        )
        brand_record = brand_result.single()
        brand = dict(brand_record["b"]) if brand_record else {}

        # 3. 查询成分列表
        ingredients_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid})-[c:CONTAINS]->(i:Ingredient) "
            "RETURN i, c.ingredient_order AS ingredient_order "
            "ORDER BY ingredient_order",
            pid=product_id,
        )
        ingredients = []
        for r in ingredients_result:
            ing = dict(r["i"])
            ing["ingredient_order"] = r["ingredient_order"]
            ingredients.append(ing)

        # 4. 查询触发的风险规则
        risks_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid})-[e:TRIGGERS_RISK]->(r:RiskRule) "
            "RETURN r, e.severity AS severity, e.evidence AS evidence, e.reason AS reason",
            pid=product_id,
        )
        risks = []
        for r in risks_result:
            rule = dict(r["r"])
            risks.append({
                "rule_id": rule.get("rule_id"),
                "rule_name": rule.get("rule_name"),
                "severity": r["severity"],
                "evidence": r["evidence"],
                "reason": r["reason"],
                "explanation": rule.get("explanation"),
            })

    return {
        "product": product,
        "brand": brand,
        "ingredients": ingredients,
        "risks": risks,
    }


@app.get("/api/pet-food/products/{product_id}/rule-evaluations")
def api_pet_food_rule_evaluations(product_id: str):
    """
    查询某产品的完整规则评估状态（triggered / passed / not_evaluable / not_applicable）。
    """
    from rule_engine import RuleEngine
    from domain.petfood_transformer import transform

    driver = get_driver()

    with driver.session() as session:
        product_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid}) RETURN p",
            pid=product_id,
        )
        product_record = product_result.single()
        if not product_record:
            raise HTTPException(404, f"Product '{product_id}' not found")
        product = dict(product_record["p"])

        ingredients_result = session.run(
            "MATCH (p:PetFoodProduct {id: $pid})-[c:CONTAINS]->(i:Ingredient) "
            "RETURN i.ingredient_name AS name",
            pid=product_id,
        )
        ingredient_names = [
            (r["name"] or "").lower().strip() for r in ingredients_result
        ]

    registry = OntologyRegistry("pet_food")
    engine = RuleEngine(registry)
    evaluations = engine.evaluate_product_full(product, ingredient_names)

    return {
        "product_id": product_id,
        "evaluations": evaluations,
    }


class PetFoodChatRequest(BaseModel):
    question: str
    context: dict | None = None


@app.post("/api/pet-food/agent/chat")
def api_pet_food_agent_chat(req: PetFoodChatRequest):
    """
    Pet Food Agent 聊天接口。
    接收自然语言问题，基于图谱证据链返回结构化回答。
    支持 LLM tool-calling（v2）+ deterministic fallback。
    Phase 30: 自动分析答案生成审核建议。
    """
    from petfood_agent_v2 import chat as chat_v2
    from petfood_agent import chat as chat_v1
    from agent_operator import analyze_agent_answer_for_suggestions

    if not req.question.strip():
        raise HTTPException(400, "问题不能为空")

    agent_run_id = f"run-{uuid.uuid4().hex[:10]}"

    from llm_config_manager import get_active_llm_config, llm_config_scope
    with llm_config_scope(get_active_llm_config()):
        try:
            result = chat_v2(req.question, context=req.context)
        except Exception:
            # Fallback to v1
            try:
                result = chat_v1(req.question)
                result["tools_used"] = []
                result["llm_used"] = False
            except Exception as e:
                raise HTTPException(500, f"Agent error: {e}")

    # Phase 30: Analyze answer for ontology operator suggestions
    suggestions = analyze_agent_answer_for_suggestions(
        req.question, result, agent_run_id=agent_run_id,
    )

    result["agent_run_id"] = agent_run_id
    result["suggestions"] = [s.model_dump() for s in suggestions]
    result["requires_review"] = len(suggestions) > 0
    result["can_submit_to_review"] = len(suggestions) > 0
    result["review_batch_id"] = None
    result["review_item_ids"] = []

    # Phase 39: Create agent trace and evaluation
    try:
        from agent_trace import create_trace, evaluate_trace
        from demo_admin.service import DemoAdminService
        trace = create_trace(
            question=req.question,
            answer=result.get("answer", ""),
            agent_run_id=agent_run_id,
            result=result,
            metadata={"mode": "runtime"},
        )
        result["trace_id"] = trace.trace_id
        # Link trace_id to suggestions so it flows through to Review Queue
        if trace:
            for s in result.get("suggestions", []):
                if isinstance(s, dict):
                    s.setdefault("metadata", {})["trace_id"] = trace.trace_id
        evaluation = evaluate_trace(trace.trace_id)
        result["evaluation_id"] = evaluation.evaluation_id
        result["evaluation_status"] = evaluation.overall_status
    except Exception:
        result["trace_id"] = None
        result["evaluation_id"] = None
        result["evaluation_status"] = None

    return result


# ── Data Pipeline API ───────────────────────────────────────────────────

from pathlib import Path as _Path
from verified_qa import VerifiedQAService
from verified_qa.evaluation import VerifiedEvaluator

verified_qa_service = VerifiedQAService(_Path(__file__).resolve().parent.parent)
verified_evaluator = VerifiedEvaluator(
    _Path(__file__).resolve().parent.parent,
    _Path(__file__).resolve().parent / ".runtime/verified-evaluations.json",
)


@app.get("/api/verified-qa/questions")
def api_verified_questions():
    """Public bounded question catalog; reference answers are never returned."""
    return {"version": verified_qa_service.catalog_version, "questions": verified_qa_service.questions()}


@app.post("/api/verified-qa/answer")
def api_verified_answer(body: dict):
    """Read-only deterministic answer over the current Pet Food sample files."""
    question_id = body.get("question_id", "")
    try:
        return verified_qa_service.answer(question_id).model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/verified-qa/evaluations")
def api_run_verified_evaluation(body: dict):
    try:
        return verified_evaluator.run(body.get("changed_assets"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/verified-qa/evaluations")
def api_list_verified_evaluations():
    return {"runs": verified_evaluator.list_runs()}


@app.get("/api/verified-qa/evaluations/compare")
def api_compare_verified_evaluations(before: str, after: str):
    try:
        return verified_evaluator.compare(before, after)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/verified-qa/evaluations/{run_id}")
def api_get_verified_evaluation(run_id: str):
    try:
        return verified_evaluator.get(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/verified-qa/feedback")
def api_verified_feedback(body: dict):
    try:
        return verified_evaluator.propose_question(body.get("question", ""), body.get("reason", ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# Phase 28 uses in-memory storage. Future phases can persist pipeline runs.
from data_pipeline import PipelineService

pipeline_service = PipelineService()


@app.get("/api/pipeline/samples")
def api_pipeline_samples():
    """List available built-in sample data sources."""
    return {"samples": pipeline_service.list_sample_sources()}


@app.get("/api/pipeline/mapping-targets")
def api_pipeline_mapping_targets(domain: str = "pet_food"):
    """Return valid ontology properties for manual field mapping."""
    try:
        schema = pipeline_service._load_schema(domain)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {name: [p.name for p in obj.properties] for name, obj in schema.object_types.items()}


@app.post("/api/pipeline/profile/sample")
def api_pipeline_profile_sample(body: dict):
    """Profile a built-in sample data source."""
    sample_name = body.get("sample_name", "")
    if not sample_name:
        raise HTTPException(400, "sample_name is required")
    try:
        profile = pipeline_service.profile_sample(sample_name)
        return profile.model_dump()
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, str(e))


@app.post("/api/pipeline/profile/csv")
def api_pipeline_profile_csv(body: dict):
    """Profile CSV content."""
    filename = body.get("filename", "upload.csv")
    content = body.get("content", "")
    if not content:
        raise HTTPException(400, "content is required")
    try:
        profile = pipeline_service.profile_csv_content(filename, content)
        return profile.model_dump()
    except Exception as e:
        raise HTTPException(400, f"Failed to profile CSV: {e}")


@app.post("/api/pipeline/profile/{fmt}")
def api_pipeline_profile_structured(fmt: str, body: dict):
    if fmt not in {"json", "ndjson"}:
        raise HTTPException(404, "Unsupported format")
    content = body.get("content", "")
    if not content:
        raise HTTPException(400, "content is required")
    try:
        return pipeline_service.profile_structured_content(body.get("filename", f"upload.{fmt}"), content, fmt).model_dump()
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/pipeline/profile/{source_id}")
def api_pipeline_get_profile(source_id: str):
    """Get a profiled data source."""
    profile = pipeline_service.get_profile(source_id)
    if not profile:
        raise HTTPException(404, f"Profile not found: {source_id}")
    return profile.model_dump()


@app.post("/api/pipeline/mappings/suggest")
def api_pipeline_suggest_mappings(body: dict):
    """Suggest field mappings for a profiled source."""
    source_id = body.get("source_id", "")
    domain = body.get("domain", "pet_food")
    if not source_id:
        raise HTTPException(400, "source_id is required")
    try:
        return pipeline_service.suggest_mappings(source_id, domain)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/pipeline/sources/{revision_id}")
def api_pipeline_source_lineage(revision_id: str):
    """Trace a source revision to its fields and mapping decisions."""
    try:
        return pipeline_service.source_catalog.source(revision_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/pipeline/lineage/target")
def api_pipeline_target_lineage(object_type: str, property_name: str):
    """Find confirmed source fields behind an ontology property."""
    return {"object_type": object_type, "property_name": property_name,
            "sources": pipeline_service.source_catalog.target(object_type, property_name)}


@app.post("/api/pipeline/mappings/decision")
def api_pipeline_mapping_decision(body: dict):
    """Record a same, alias, or separate decision for a source field."""
    try:
        return pipeline_service.decide_mapping(
            body.get("revision_id", ""), body.get("field_id", ""),
            body.get("target_object_type", ""), body.get("target_property", ""),
            body.get("resolution", ""), body.get("domain", "pet_food"),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pipeline/import-plan")
def api_pipeline_create_import_plan(body: dict):
    """Create an import plan from a profiled source."""
    source_id = body.get("source_id", "")
    domain = body.get("domain", "pet_food")
    object_mappings = body.get("object_mappings")
    link_mappings = body.get("link_mappings")
    if not source_id:
        raise HTTPException(400, "source_id is required")
    try:
        plan = pipeline_service.create_import_plan(
            source_id, domain, object_mappings, link_mappings, unit_confirmations=body.get("unit_confirmations"),
        )
        return plan.model_dump()
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/pipeline/relationship-import-plan")
def api_pipeline_create_relationship_import_plan(body: dict):
    """Create a relationship import plan from a profiled CSV source."""
    source_id = body.get("source_id", "")
    domain = body.get("domain", "pet_food")
    link_type = body.get("link_type", "")
    source_id_column = body.get("source_id_column", "")
    target_id_column = body.get("target_id_column", "")
    source_object_type = body.get("source_object_type", "")
    target_object_type = body.get("target_object_type", "")
    property_columns = body.get("property_columns", [])
    if not source_id or not link_type or not source_id_column or not target_id_column:
        raise HTTPException(400, "source_id, link_type, source_id_column, and target_id_column are required")
    try:
        plan = pipeline_service.create_relationship_import_plan(
            source_id=source_id,
            domain=domain,
            link_type=link_type,
            source_id_column=source_id_column,
            target_id_column=target_id_column,
            source_object_type=source_object_type,
            target_object_type=target_object_type,
            property_columns=property_columns,
        )
        return plan.model_dump()
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/pipeline/link-types/{domain}")
def api_pipeline_get_link_types(domain: str):
    """Get available link types and their source/target object types for a domain."""
    try:
        schema = pipeline_service._load_schema(domain)
        result = {}
        for name, lt in schema.link_types.items():
            if name == "TRIGGERS_RISK":
                continue  # Not available for user upload
            result[name] = {
                "name": name,
                "source_type": lt.source_type,
                "target_type": lt.target_type,
                "description": lt.description,
            }
        return {"link_types": result}
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/pipeline/import-plan/{plan_id}")
def api_pipeline_get_import_plan(plan_id: str):
    """Get an import plan by ID."""
    plan = pipeline_service.get_import_plan(plan_id)
    if not plan:
        raise HTTPException(404, f"Import plan not found: {plan_id}")
    return plan.model_dump()


@app.get("/api/pipeline/import-plans")
def api_pipeline_list_import_plans():
    """List all import plans."""
    plans = pipeline_service.list_import_plans()
    return {"plans": [p.model_dump() for p in plans]}


# ── Review Queue API ──────────────────────────────────────────────────────

from review_queue import (
    ReviewDecision,
    submit_import_plan_to_review,
    list_review_items,
    get_review_item,
    approve_review_item,
    reject_review_item,
    apply_review_item,
    apply_approved_batch,
    get_review_summary,
    list_review_batches,
    get_review_batch,
    set_pipeline_service,
)

# Wire pipeline service into review queue
set_pipeline_service(pipeline_service)


@app.post("/api/review/from-import-plan/{plan_id}")
def api_review_submit_plan(plan_id: str):
    """Submit an ImportPlan to the review queue."""
    try:
        batch = submit_import_plan_to_review(plan_id)
        # Store review linkage on the import plan
        pipeline_service.mark_plan_submitted_to_review(plan_id, batch.id)
        items = list_review_items(batch_id=batch.id)
        return {
            "batch": batch.model_dump(),
            "items_created": len(items),
            "item_ids": [i.id for i in items],
        }
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/review/items")
def api_review_list_items(
    status: str | None = None,
    source: str | None = None,
    batch_id: str | None = None,
    type: str | None = None,
):
    """List review items with optional filters."""
    items = list_review_items(status=status, source=source, batch_id=batch_id, type=type)
    return {"items": [i.model_dump() for i in items]}


@app.get("/api/review/items/{item_id}")
def api_review_get_item(item_id: str):
    """Get a single review item."""
    item = get_review_item(item_id)
    if item is None:
        raise HTTPException(404, f"Review item not found: {item_id}")
    return item.model_dump()


@app.post("/api/review/items/{item_id}/approve")
def api_review_approve(item_id: str, body: dict):
    """Approve a pending review item."""
    try:
        decision = ReviewDecision(
            decision="approve",
            reason=body.get("reason", ""),
            reviewed_by=body.get("reviewed_by", "demo_user"),
        )
        item = approve_review_item(item_id, decision)
        return item.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/review/items/{item_id}/reject")
def api_review_reject(item_id: str, body: dict):
    """Reject a pending review item."""
    try:
        decision = ReviewDecision(
            decision="reject",
            reason=body.get("reason", ""),
            reviewed_by=body.get("reviewed_by", "demo_user"),
        )
        item = reject_review_item(item_id, decision)
        return item.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/review/items/{item_id}/apply")
def api_review_apply(item_id: str):
    """Apply an approved review item to the graph."""
    try:
        result = apply_review_item(item_id)
        return result.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/review/batches")
def api_review_list_batches():
    """List all review batches."""
    batches = list_review_batches()
    return {"batches": [b.model_dump() for b in batches]}


@app.get("/api/review/batches/{batch_id}")
def api_review_get_batch(batch_id: str):
    """Get a single review batch."""
    batch = get_review_batch(batch_id)
    if batch is None:
        raise HTTPException(404, f"Review batch not found: {batch_id}")
    return batch.model_dump()


@app.post("/api/review/batches/{batch_id}/apply-approved")
def api_review_apply_batch(batch_id: str):
    """Apply all approved items in a batch."""
    try:
        batch_result = apply_approved_batch(batch_id)
        return {
            "results": [r.model_dump() for r in batch_result["results"]],
            "before_snapshot_id": batch_result.get("before_snapshot_id"),
            "after_snapshot_id": batch_result.get("after_snapshot_id"),
            "diff_id": batch_result.get("diff_id"),
            "applied": sum(1 for r in batch_result["results"] if r.applied),
            "failed": sum(1 for r in batch_result["results"] if not r.applied),
        }
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/review/summary")
def api_review_summary():
    """Get review queue summary statistics."""
    return get_review_summary().model_dump()


# ── Agent Operator API ────────────────────────────────────────────────────

from agent_operator import (
    AgentSuggestedAction,
    submit_agent_suggestions_to_review,
)


@app.post("/api/agent/suggestions/submit-review")
def api_agent_submit_suggestions(body: dict):
    """Submit agent suggestions to the review queue."""
    agent_run_id = body.get("agent_run_id", "")
    user_message = body.get("user_message", "")
    raw_suggestions = body.get("suggestions", [])

    if not raw_suggestions:
        raise HTTPException(400, "No suggestions provided")

    try:
        suggestions = [AgentSuggestedAction(**s) for s in raw_suggestions]
        batch = submit_agent_suggestions_to_review(
            suggestions, agent_run_id=agent_run_id, user_message=user_message,
        )
        items = list_review_items(batch_id=batch.id)
        item_ids = [i.id for i in items]

        # Phase 39: Update trace with review info if trace_id provided
        trace_id = body.get("trace_id")
        if trace_id:
            try:
                at_update_review_info(trace_id, batch.id, item_ids)
            except Exception:
                pass

        return {
            "batch": {"id": batch.id, "item_count": len(items)},
            "items_created": len(items),
            "item_ids": item_ids,
        }
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- Demo Admin Endpoints ----


def _get_demo_admin_service():
    from demo_admin import DemoAdminService
    return DemoAdminService(driver=get_driver(), pipeline_service=pipeline_service)


@app.get("/api/demo/state")
def api_demo_state():
    """Return current demo state."""
    svc = _get_demo_admin_service()
    return {
        **svc.get_state().model_dump(),
        "reset_enabled": legacy_demo_writes_enabled() and svc.is_enabled(),
    }


@app.post("/api/demo/reset", dependencies=[Depends(require_legacy_demo_writes)])
def api_demo_reset(body: dict):
    """Reset demo to seeded or clean mode. Requires confirm=true."""
    from demo_admin import DemoAdminService as _DAS
    if not _DAS.is_enabled():
        raise HTTPException(403, "Demo admin reset is disabled. Set DEMO_ADMIN_ENABLED=true for local demo use.")
    mode = body.get("mode")
    confirm = body.get("confirm", False)
    if mode not in ("seeded", "clean"):
        raise HTTPException(400, "mode must be 'seeded' or 'clean'")
    if not confirm:
        raise HTTPException(400, "confirm must be true")
    svc = _get_demo_admin_service()
    return svc.reset(mode).model_dump()


@app.post("/api/demo/seed", dependencies=[Depends(require_legacy_demo_writes)])
def api_demo_seed(body: dict):
    """Seed Pet Food demo graph. Requires confirm=true."""
    from demo_admin import DemoAdminService as _DAS
    if not _DAS.is_enabled():
        raise HTTPException(403, "Demo admin reset is disabled. Set DEMO_ADMIN_ENABLED=true for local demo use.")
    if not body.get("confirm", False):
        raise HTTPException(400, "confirm must be true")
    svc = _get_demo_admin_service()
    return svc.seed().model_dump()


@app.post("/api/demo/clear", dependencies=[Depends(require_legacy_demo_writes)])
def api_demo_clear(body: dict):
    """Clear graph and runtime review state. Requires confirm=true."""
    from demo_admin import DemoAdminService as _DAS
    if not _DAS.is_enabled():
        raise HTTPException(403, "Demo admin reset is disabled. Set DEMO_ADMIN_ENABLED=true for local demo use.")
    if not body.get("confirm", False):
        raise HTTPException(400, "confirm must be true")
    svc = _get_demo_admin_service()
    return svc.clear().model_dump()


# ---- Build Scenario Endpoints ----


@app.get("/api/pipeline/build-scenarios")
def api_list_build_scenarios():
    """List available build scenario templates."""
    from build_scenario import BuildScenarioService
    svc = BuildScenarioService()
    return [s.model_dump() for s in svc.list_scenarios()]


@app.post("/api/pipeline/build-scenario")
def api_create_build_plan(body: dict):
    """Create a build plan from a scenario template."""
    from build_scenario import BuildScenarioService
    scenario_id = body.get("scenario_id")
    if not scenario_id:
        raise HTTPException(400, "scenario_id is required")
    svc = BuildScenarioService()
    try:
        plan = svc.create_build_plan(scenario_id)
        return plan.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/pipeline/build-plans")
def api_list_build_plans():
    """List all build plans."""
    from build_scenario import BuildScenarioService
    svc = BuildScenarioService()
    return [p.model_dump() for p in svc.list_build_plans()]


@app.get("/api/pipeline/build-plans/{plan_id}")
def api_get_build_plan(plan_id: str):
    """Get a specific build plan."""
    from build_scenario import BuildScenarioService
    svc = BuildScenarioService()
    plan = svc.get_build_plan(plan_id)
    if not plan:
        raise HTTPException(404, "Build plan not found")
    return plan.model_dump()


@app.post("/api/review/from-build-plan/{plan_id}")
def api_submit_build_plan_to_review(plan_id: str):
    """Submit a build plan to the review queue."""
    from build_scenario import BuildScenarioService
    svc = BuildScenarioService()
    try:
        return svc.submit_to_review(plan_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ── Graph Snapshot / Diff / Rollback ────────────────────────────

from graph_snapshot import (
    create_snapshot as gs_create_snapshot,
    list_snapshots as gs_list_snapshots,
    get_snapshot as gs_get_snapshot,
    compare_snapshots as gs_compare_snapshots,
    list_diffs as gs_list_diffs,
    get_diff as gs_get_diff,
    restore_snapshot as gs_restore_snapshot,
    is_restore_enabled as gs_is_restore_enabled,
)


@app.get("/api/graph/snapshots")
def api_list_snapshots():
    """List graph snapshots."""
    return {"snapshots": [s.model_dump() for s in gs_list_snapshots()]}


@app.get("/api/graph/snapshots/{snapshot_id}")
def api_get_snapshot(snapshot_id: str):
    """Get a single snapshot."""
    snap = gs_get_snapshot(snapshot_id)
    if not snap:
        raise HTTPException(404, f"Snapshot {snapshot_id} not found")
    return snap.model_dump()


@app.post("/api/graph/snapshots")
def api_create_snapshot(body: dict):
    """Create a manual graph snapshot."""
    reason = body.get("reason", "manual")
    title = body.get("title", "")
    metadata = body.get("metadata", {})
    try:
        snap = gs_create_snapshot(reason=reason, title=title, metadata=metadata)
        return snap.model_dump()
    except Exception as e:
        raise HTTPException(500, f"Failed to create snapshot: {e}")


@app.post("/api/graph/snapshots/compare")
def api_compare_snapshots(body: dict):
    """Compare two snapshots."""
    before_id = body.get("before_snapshot_id", "")
    after_id = body.get("after_snapshot_id", "")
    if not before_id or not after_id:
        raise HTTPException(400, "before_snapshot_id and after_snapshot_id are required")
    try:
        diff = gs_compare_snapshots(before_id, after_id)
        return diff.model_dump()
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Failed to compare snapshots: {e}")


@app.get("/api/graph/diffs")
def api_list_diffs():
    """List graph diffs."""
    return {"diffs": [d.model_dump() for d in gs_list_diffs()]}


@app.get("/api/graph/diffs/{diff_id}")
def api_get_diff(diff_id: str):
    """Get a single diff."""
    diff = gs_get_diff(diff_id)
    if not diff:
        raise HTTPException(404, f"Diff {diff_id} not found")
    return diff.model_dump()


@app.post("/api/graph/snapshots/{snapshot_id}/restore", dependencies=[Depends(require_legacy_demo_writes)])
def api_restore_snapshot(snapshot_id: str, body: dict):
    """Restore graph from a snapshot."""
    if not gs_is_restore_enabled():
        raise HTTPException(403, "Snapshot restore is disabled (SNAPSHOT_RESTORE_ENABLED=false)")
    confirm = body.get("confirm", False)
    if not confirm:
        raise HTTPException(400, "confirm=true is required for restore")
    try:
        result = gs_restore_snapshot(snapshot_id, confirm=True)
        return result.model_dump()
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Failed to restore snapshot: {e}")


# ── Rule Studio ──────────────────────────────────────────────────

from rule_studio import (
    list_rules as rs_list_rules,
    get_rule_detail as rs_get_rule_detail,
    get_evaluation_summary as rs_get_evaluation_summary,
    get_product_rules as rs_get_product_rules,
    simulate_rule as rs_simulate_rule,
)
from rule_studio.models import SimulationRequest


@app.get("/api/rule-studio/rules")
def api_rule_studio_list():
    """List all rules."""
    rules = rs_list_rules()
    return {"rules": [r.model_dump() for r in rules]}


@app.get("/api/rule-studio/rules/{rule_id}")
def api_rule_studio_detail(rule_id: str):
    """Get rule detail with explanation and examples."""
    try:
        detail = rs_get_rule_detail(rule_id)
        return detail.model_dump()
    except (KeyError, ValueError) as e:
        raise HTTPException(404, str(e))


@app.get("/api/rule-studio/evaluation-summary")
def api_rule_studio_evaluation():
    """Get rule evaluation coverage summary."""
    try:
        summary = rs_get_evaluation_summary()
        return summary.model_dump()
    except Exception as e:
        raise HTTPException(500, f"Failed to evaluate rules: {e}")


@app.get("/api/rule-studio/products/{product_id}/rules")
def api_rule_studio_product_rules(product_id: str):
    """Get all rule results for a specific product."""
    try:
        results = rs_get_product_rules(product_id)
        return {"product_id": product_id, "results": results}
    except Exception as e:
        raise HTTPException(500, f"Failed to get product rules: {e}")


@app.post("/api/rule-studio/simulate")
def api_rule_studio_simulate(body: dict):
    """Simulate a rule against custom input. Does NOT write to graph."""
    rule_id = body.get("rule_id", "")
    if not rule_id:
        raise HTTPException(400, "rule_id is required")
    try:
        req = SimulationRequest(
            rule_id=rule_id,
            object_type=body.get("object_type", "PetFoodProduct"),
            properties=body.get("properties", {}),
            ingredient_names=body.get("ingredient_names", []),
            ingredients_complete=body.get("ingredients_complete", False),
        )
        result = rs_simulate_rule(req)
        return result.model_dump()
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Simulation failed: {e}")


# ── Agent Trace & Evaluation ────────────────────────────────────

from agent_trace import (
    create_trace as at_create_trace,
    list_traces as at_list_traces,
    get_trace as at_get_trace,
    evaluate_trace as at_evaluate_trace,
    get_evaluation as at_get_evaluation,
    list_evaluations as at_list_evaluations,
    update_trace_review_status as at_update_review_status,
    update_trace_review_info as at_update_review_info,
)

from agent_trace.feedback import (
    QueryFeedback,
    read_feedback,
    save_feedback,
    review_feedback,
)
from agent_trace.evaluation_workbench import (
    EvaluationWorkbench,
    EvaluationCase,
    EvaluationRequest,
    digest,
)

question_evaluator = EvaluationWorkbench(
    _Path(__file__).resolve().parent.parent,
    _Path(__file__).resolve().parent / ".runtime",
)


@app.get('/api/agent/question-evaluations/cases')
def api_question_cases():
    from llm_config_manager import get_active_status
    return {'cases': question_evaluator.cases(), 'latest_results': question_evaluator.latest_results(), 'model': get_active_status()}


@app.post('/api/agent/question-evaluations/cases')
def api_add_question_case(request: EvaluationCase):
    if request.source_feedback_id and not any(r['id'] == request.source_feedback_id for r in read_feedback()):
        raise HTTPException(404, 'Feedback not found')
    try:
        case = question_evaluator.save_case(request)
        if request.source_feedback_id:
            review_feedback(request.source_feedback_id, 'processed', 'Converted to an evaluation case', case['id'])
        return case
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.put('/api/agent/question-evaluations/cases/{case_id}')
def api_edit_question_case(case_id: str, request: EvaluationCase):
    try:
        return question_evaluator.save_case(request, case_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/agent/question-evaluations/runs')
def api_question_runs():
    return {'runs': question_evaluator.list_runs()}


@app.post('/api/agent/question-evaluations/runs')
def api_run_question_evaluation(request: EvaluationRequest, tasks: BackgroundTasks):
    from llm_config_manager import get_active_status, get_active_llm_config, llm_config_scope
    from ontology_registry import OntologyRegistry
    frozen_config = get_active_llm_config()
    try:
        with llm_config_scope(frozen_config):
            run = question_evaluator.start(request, get_active_status(), digest(OntologyRegistry('pet_food').get_schema()))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    def query(question, mode):
        with llm_config_scope(frozen_config):
            return api_pet_food_agent_chat(PetFoodChatRequest(question=question, context={'execution_mode': mode}))
    tasks.add_task(question_evaluator.execute, run['id'], query)
    return run


@app.get('/api/agent/question-evaluations/runs/{run_id}')
def api_question_run(run_id: str):
    try:
        return question_evaluator.get_run(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


class ResultReviewRequest(BaseModel):
    decision: str
    note: str = ''


@app.patch('/api/agent/question-evaluations/runs/{run_id}/cases/{case_id}/review')
def api_review_question_result(run_id: str, case_id: str, request: ResultReviewRequest):
    try:
        return question_evaluator.review_result(run_id, case_id, request.decision, request.note)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/agent/question-evaluations/compare')
def api_compare_question_runs(before: str, after: str, case_id: str):
    try:
        return question_evaluator.compare(before, after, case_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/agent/feedback')
def api_query_feedback_list():
    return {'feedback': list(reversed(read_feedback()))}


class FeedbackReviewRequest(BaseModel):
    review_status: str
    note: str = ''


@app.patch('/api/agent/feedback/{feedback_id}/review')
def api_review_query_feedback(feedback_id: str, request: FeedbackReviewRequest):
    try:
        return review_feedback(feedback_id, request.review_status, request.note[:2000])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent/feedback")
def api_agent_feedback(request: QueryFeedback):
    try:
        return save_feedback(request, at_get_trace(request.trace_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/agent/feedback/{trace_id}")
def api_agent_feedback_detail(trace_id: str):
    return {"feedback": next((row for row in read_feedback() if row["trace_id"] == trace_id), None)}


@app.get("/api/agent/traces")
def api_agent_traces(limit: int = 50, status: str = None):
    """List agent traces."""
    traces = at_list_traces(limit=limit, status=status)
    return {"traces": [t.model_dump() for t in traces]}


@app.get("/api/agent/traces/{trace_id}")
def api_agent_trace_detail(trace_id: str):
    """Get a single trace."""
    trace = at_get_trace(trace_id)
    if not trace:
        raise HTTPException(404, f"Trace {trace_id} not found")
    return trace.model_dump()


@app.get("/api/agent/evaluations")
def api_agent_evaluations(limit: int = 50):
    """List evaluations."""
    evals = at_list_evaluations(limit=limit)
    return {"evaluations": [e.model_dump() for e in evals]}


@app.get("/api/agent/evaluations/{evaluation_id}")
def api_agent_evaluation_detail(evaluation_id: str):
    """Get a single evaluation."""
    ev = at_get_evaluation(evaluation_id)
    if not ev:
        raise HTTPException(404, f"Evaluation {evaluation_id} not found")
    return ev.model_dump()


@app.post("/api/agent/traces/{trace_id}/evaluate")
def api_agent_trace_evaluate(trace_id: str):
    """Re-run evaluation on a trace."""
    try:
        ev = at_evaluate_trace(trace_id)
        return ev.model_dump()
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/agent/traces/{trace_id}/refresh-review-status")
def api_agent_trace_refresh_review(trace_id: str):
    """Refresh review status from Review Queue."""
    trace = at_update_review_status(trace_id)
    if not trace:
        raise HTTPException(404, f"Trace {trace_id} not found")
    return trace.model_dump()


# ── Scenario Run API (Phase 41) ────────────────────────────────────────────

from scenario_run import (
    list_predefined_scenarios,
    create_run as create_scenario_run,
    list_runs as list_scenario_runs,
    get_run as get_scenario_run,
    start_step,
    complete_step,
    skip_step,
    attach_artifact,
    complete_run,
    get_demo_health,
)


@app.get("/api/scenario-runs/scenarios")
def api_list_scenarios():
    """List predefined demo scenarios."""
    return {"scenarios": [s.model_dump() for s in list_predefined_scenarios()]}


@app.post("/api/scenario-runs")
def api_create_scenario_run(body: dict):
    """Create a new scenario run."""
    scenario_id = body.get("scenario_id", "")
    if not scenario_id:
        raise HTTPException(400, "scenario_id required")
    try:
        run = create_scenario_run(scenario_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/scenario-runs")
def api_list_scenario_runs():
    """List recent scenario runs."""
    return {"runs": [r.model_dump() for r in list_scenario_runs()]}


@app.get("/api/scenario-runs/{run_id}")
def api_get_scenario_run(run_id: str):
    """Get a specific scenario run."""
    run = get_scenario_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run.model_dump()


@app.post("/api/scenario-runs/{run_id}/steps/{step_id}/start")
def api_start_step(run_id: str, step_id: str):
    """Start a scenario step."""
    try:
        run = start_step(run_id, step_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/scenario-runs/{run_id}/steps/{step_id}/complete")
def api_complete_step(run_id: str, step_id: str, body: dict = None):
    """Complete a scenario step."""
    try:
        result_summary = (body or {}).get("result_summary", "")
        run = complete_step(run_id, step_id, result_summary)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/scenario-runs/{run_id}/steps/{step_id}/skip")
def api_skip_step(run_id: str, step_id: str):
    """Skip a scenario step."""
    try:
        run = skip_step(run_id, step_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/scenario-runs/{run_id}/attach-artifact")
def api_attach_artifact(run_id: str, body: dict):
    """Attach an artifact to a scenario run."""
    artifact_type = body.get("artifact_type", "")
    artifact_id = body.get("artifact_id", "")
    if not artifact_type or not artifact_id:
        raise HTTPException(400, "artifact_type and artifact_id required")
    try:
        run = attach_artifact(run_id, artifact_type, artifact_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/scenario-runs/{run_id}/complete")
def api_complete_scenario_run(run_id: str):
    """Mark a scenario run as completed."""
    try:
        run = complete_run(run_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/demo/health")
def api_demo_health():
    """Check demo readiness."""
    return get_demo_health()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8765)


# Multi-source assisted import: explicit previews and Review Queue submission.
from assisted_build_api import router as assisted_build_router

app.include_router(assisted_build_router)

from ontology_design.api import router as ontology_design_router

app.include_router(ontology_design_router)

from retail_returns.api import router as retail_returns_router
from retail_returns.build_api import router as retail_build_router
from retail_returns.policy_review import router as retail_policy_review_router

app.include_router(retail_returns_router)
app.include_router(retail_build_router)
app.include_router(retail_policy_review_router)
