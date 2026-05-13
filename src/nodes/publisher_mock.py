"""发布 Mock"""

from typing import Dict, Any


async def mock_publish(
    video_path: str,
    region: str,
    platform: str,
    script_content: str
) -> Dict[str, Any]:
    """模拟发布流程"""

    # 根据平台和地区生成建议的标题和标签
    titles = {
        ("korea", "tiktok"): "이 제품 진짜 대박! #뷰티 #추천",
        ("korea", "instagram"): "New Favorite Find ✨ #beauty #kbeauty",
        ("taiwan", "tiktok"): "這個真的超好用！ #美妝 #推薦",
        ("taiwan", "instagram"): "近期愛用好物分享 💕 #美妝 #保養",
    }

    hashtags = {
        "korea": ["#뷰티", "#추천", "#신상", "#핫딜", "#인생템"],
        "taiwan": ["#美妝", "#推薦", "#新品", "#限時", "#必買"],
    }

    best_times = {
        "tiktok": "19:00-22:00",
        "instagram": "12:00-14:00, 19:00-21:00",
    }

    key = (region, platform)
    title = titles.get(key, "Amazing Product! #recommend")
    tag_list = hashtags.get(region, ["#beauty", "#recommend"])
    best_time = best_times.get(platform, "19:00-21:00")

    return {
        "platform": platform,
        "region": region,
        "status": "mock_published",
        "title": title,
        "hashtags": tag_list,
        "best_posting_time": best_time,
        "engagement_estimate": "中等",
        "note": "这是模拟发布，未实际调用平台 API"
    }
