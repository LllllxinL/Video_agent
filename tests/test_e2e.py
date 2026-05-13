"""端到端集成测试 —— 模拟完整用户流程（Mock 模式，不依赖外部 API）"""
import sys, os, asyncio, json, time, shutil
from pathlib import Path
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.database import init_db, get_db, Project, Script, Video, GenerationLog
from src.models import CreativeInput, StructuredInfo, ScriptDraft
from src.nodes.creative_parser import parse_creative_input
from src.nodes.script_generator import generate_script_draft
from src.nodes.experts import generate_all_variants
from src.nodes.quality_checker import batch_check_quality
from src.nodes.prompt_compressor import compress_prompt
from src.nodes.safety_checker import check_safety
from src.nodes.post_processor import add_subtitles
from src.providers.mock import MockProvider
from src.utils.cost_tracker import write_gen_log, add_actual_cost, flush_provider_logs
from config.settings import OUTPUT_DIR, MAX_CONCURRENT_GENERATIONS

init_db()
RESULTS = {"passed": 0, "failed": 0, "checks": []}


def check(name: str, condition: bool, detail: str = ""):
    RESULTS["checks"].append((name, condition, detail))
    if condition:
        RESULTS["passed"] += 1
        print(f"  ✅ {name}")
    else:
        RESULTS["failed"] += 1
        print(f"  ❌ {name} — {detail}")


async def run_e2e():
    project_id = f"e2e_{datetime.now().strftime('%H%M%S')}"
    n = 2  # 2 variants × 4 combos = 8 videos
    total = n * 4
    out_dir = Path(OUTPUT_DIR) / project_id
    out_dir.mkdir(parents=True, exist_ok=True)

    # ============================================================
    print("=" * 60)
    print("STAGE 1 — 创意解析")
    print("=" * 60)

    # 1a) 极简模式
    ci_minimal = CreativeInput(mode="minimal", text="夏天油皮救星，美白精华一抹化水，清爽不黏腻")
    structured = await parse_creative_input(ci_minimal)
    check("极简模式解析返回对象", structured is not None)
    check("解析出产品名", len(structured.product_name) > 0, structured.product_name)
    print(f"     产品={structured.product_name}, 卖点={structured.selling_points}, 受众={structured.target_audience}, 调性={structured.brand_tone}")

    # 1b) 标准模式（不调 LLM，直接透传）
    ci_std = CreativeInput(
        mode="standard", product_name="XX美白精华", selling_points=["清爽", "维C"],
        target_audience="油皮", brand_tone="专业", creative_angle="夏日护肤",
    )
    structured2 = await parse_creative_input(ci_std)
    check("标准模式透传产品名", structured2.product_name == "XX美白精华")

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 2 — 样稿生成")
    print("=" * 60)

    draft = await generate_script_draft(structured)
    check("样稿有内容", len(draft.content) > 0)
    check("样稿有旁白或画面描述", len(draft.voiceover) > 0 or len(draft.visual_prompt) > 0)
    print(f"     内容长度={len(draft.content)}, 旁白长度={len(draft.voiceover)}, visual_prompt长度={len(draft.visual_prompt)}")

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 3 — 批量裂变 (n=2 × 4 = 8 scripts)")
    print("=" * 60)

    t0 = time.monotonic()
    scripts = await generate_all_variants(draft=draft, structured_info=structured.model_dump(), n=n)
    elapsed = time.monotonic() - t0
    check(f"生成 {total} 条脚本", len(scripts) == total, f"got {len(scripts)}")
    check("变体索引覆盖 0~1", {s.variant_index for s in scripts} == {0, 1})
    check("地区覆盖 korea+taiwan", {s.region for s in scripts} == {"korea", "taiwan"})
    check("平台覆盖 tiktok+instagram", {s.platform for s in scripts} == {"tiktok", "instagram"})
    check("每条有内容", all(len(s.content) > 0 for s in scripts))
    print(f"     耗时 {elapsed:.1f}s")

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 4 — 自动质检")
    print("=" * 60)

    scripts = await batch_check_quality(scripts=scripts, original_content=draft.content, product_name=structured.product_name)
    passed_qa = sum(1 for s in scripts if s.status == "qa_passed")
    warning_qa = sum(1 for s in scripts if s.status == "qa_warning")
    check("质检状态非空", all(s.status != "pending" for s in scripts))
    check(f"qa_passed {passed_qa} 条", passed_qa > 0)
    print(f"     passed={passed_qa} warning={warning_qa}")

    # 保存脚本到 DB, 记录 script_id 映射
    script_id_map: dict[tuple, str] = {}
    with get_db() as db:
        for s in scripts:
            rec = Script(project_id=project_id, variant_index=s.variant_index, region=s.region, platform=s.platform, content=s.content, visual_prompt=s.visual_prompt, qa_result=s.qa_result, status=s.status)
            db.add(rec)
            db.flush()
            script_id_map[(s.variant_index, s.region, s.platform)] = rec.id
    check("脚本 ID 映射完整", len(script_id_map) == total, f"got {len(script_id_map)}")

    # 创建项目
    with get_db() as db:
        db.add(Project(id=project_id, name="E2E测试", input_mode="minimal", raw_input=ci_minimal.text, creative_info=structured.model_dump(), draft_script={"content": draft.content}, draft_approved=True, status="generating", total_scripts=total))
    check("项目创建成功", True)

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 5 — 并发视频合成 (Semaphore 5)")
    print("=" * 60)

    provider = MockProvider()
    sem = asyncio.Semaphore(MAX_CONCURRENT_GENERATIONS)
    completed = 0

    async def process_one(script):
        nonlocal completed
        # pre-check
        vp = await compress_prompt(script.visual_prompt)
        safety = await check_safety(vp)
        if not safety["safe"]:
            return {"region": script.region, "platform": script.platform, "ok": False, "reason": safety["reason"]}

        async with sem:
            out_path = str(out_dir / f"{script.region}_{script.platform}_{script.variant_index}.mp4")
            result = await provider.submit_and_wait(prompt=vp, output_path=out_path)

            if result.status == "completed":
                final_path = out_path.replace(".mp4", "_final.mp4")
                await add_subtitles(out_path, script.content[:100], final_path)
                completed += 1
                return {"region": script.region, "platform": script.platform, "ok": True, "path": final_path}
            return {"region": script.region, "platform": script.platform, "ok": False, "error": result.error_message}

    t0 = time.monotonic()
    results = await asyncio.gather(*[process_one(s) for s in scripts])
    vid_elapsed = time.monotonic() - t0

    for r in results:
        label = f"{r['region']}-{r['platform']}"
        if r["ok"]:
            check(f"视频 {label} 完成", True)
        else:
            check(f"视频 {label} 完成", False, r.get("error", r.get("reason", "?")))

    check(f"总耗时 (并发)", True, f"{vid_elapsed:.1f}s (串行估约 {len(scripts)*2:.0f}s)")
    check(f"成功率 {completed}/{total}", completed == total, f"{completed}/{total}")

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 6 — 视频文件 & 数据库记录")
    print("=" * 60)

    output_files = list(out_dir.glob("*.mp4"))
    check("输出目录有 mp4 文件", len(output_files) > 0, f"共 {len(output_files)} 个")
    for f in output_files:
        size_kb = f.stat().st_size / 1024
        check(f"{f.name} 大小正常", size_kb > 1, f"{size_kb:.0f} KB")

    # 存 Video 记录 + 写 GenerationLog
    with get_db() as db:
        for s in scripts:
            vid_key = (s.variant_index, s.region, s.platform)
            sid = script_id_map.get(vid_key, "")
            if not sid:
                continue
            video_path = str(out_dir / f"{s.region}_{s.platform}_{s.variant_index}_final.mp4")
            if not os.path.exists(video_path):
                video_path = str(out_dir / f"{s.region}_{s.platform}_{s.variant_index}.mp4")
            db.add(Video(script_id=sid, project_id=project_id, provider="mock", file_path=video_path, status="completed", cost=0.0))

    # gen_log 验证
    check("Provider gen_logs 非空", len(provider.gen_logs) > 0, f"{len(provider.gen_logs)} entries")
    for entry in provider.gen_logs[:3]:
        print(f"      {entry}")

    # GenerationLog 写入
    write_gen_log("e2e_test", "mock", "completed", duration_ms=int(vid_elapsed * 1000), cost=0.0)
    add_actual_cost(project_id, 0.0)

    # ============================================================
    print("\n" + "=" * 60)
    print("STAGE 7 — 数据库验证")
    print("=" * 60)

    with get_db() as db:
        proj = db.query(Project).filter(Project.id == project_id).first()
        check("项目记录存在", proj is not None)
        if proj:
            check("项目 status=generating (未更新前)", proj.status == "generating", proj.status)
            proj.status = "completed"
            proj.completed_videos = completed
            proj.completed_at = datetime.utcnow()

        script_count = db.query(Script).filter(Script.project_id == project_id).count()
        check(f"Scripts 表 {total} 条", script_count == total, f"got {script_count}")

        video_count = db.query(Video).filter(Video.project_id == project_id).count()
        check(f"Videos 表记录 > 0", video_count > 0, f"got {video_count}")

    # ============================================================
    # 摘要
    print("\n" + "=" * 60)
    total_checks = RESULTS["passed"] + RESULTS["failed"]
    print(f"E2E 完成: {RESULTS['passed']}/{total_checks} 通过, {RESULTS['failed']} 失败")
    if RESULTS["failed"] > 0:
        print("\n失败项:")
        for name, ok, detail in RESULTS["checks"]:
            if not ok:
                print(f"  ❌ {name}: {detail}")
    print("=" * 60)

    return RESULTS


if __name__ == "__main__":
    asyncio.run(run_e2e())
