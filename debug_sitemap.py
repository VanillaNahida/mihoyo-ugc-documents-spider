import requests
import json
import sys

# 站点地图URL
url = "https://act-webstatic.mihoyo.com/ugc-tutorial/knowledge/cn/zh-cn/textMap.json?game_biz=hk4eugc_cn&lang=zh-cn"

# 下载站点地图
try:
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
        'Accept': 'application/json'
    }
    response = requests.get(url, headers=headers)
    response.raise_for_status()
    
    # 尝试解析JSON
    data = response.json()
    
    # 打印数据类型和结构
    print(f"数据类型: {type(data)}")
    if isinstance(data, dict):
        print(f"数据键: {list(data.keys())}")
        # 打印部分数据样例
        print("\n数据样例:")
        print(json.dumps(data, ensure_ascii=False, indent=2)[:1000])
    
    # 尝试查找可能的页面ID
    print("\n尝试查找页面ID:")
    if isinstance(data, dict):
        # 遍历所有键值对
        for key, value in data.items():
            print(f"键: {key}, 类型: {type(value)}")
            if isinstance(value, dict):
                print(f"  子键: {list(value.keys())}")
            elif isinstance(value, list):
                print(f"  列表长度: {len(value)}")
                if len(value) > 0:
                    print(f"  第一个元素类型: {type(value[0])}")
                    if isinstance(value[0], dict):
                        print(f"  第一个元素键: {list(value[0].keys())}")
    
    # 保存原始数据到文件以便进一步分析
    with open('sitemap_debug.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("\n数据已保存到 sitemap_debug.json")
    
except Exception as e:
    print(f"错误: {e}")
    print(f"响应状态码: {response.status_code}")
    print(f"响应内容前500字符: {response.text[:500]}")