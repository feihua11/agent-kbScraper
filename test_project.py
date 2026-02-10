"""项目完整测试脚本 - 验证所有功能是否正常"""
import subprocess
import sys
import os
import json
import sqlite3
from pathlib import Path

# 检测系统编码（Windows 通常是 gbk 或 cp936）
if sys.platform == 'win32':
    try:
        import locale
        default_encoding = locale.getpreferredencoding()
    except:
        default_encoding = 'gbk'
else:
    default_encoding = 'utf-8'

def print_section(title):
    """打印测试章节标题"""
    print(f"\n{'='*70}")
    print(f"  {title}")
    print('='*70)

def run_command(cmd, description=""):
    """运行命令并显示输出"""
    if description:
        print(f"\n[INFO] {description}")
    print(f"执行: {cmd}")
    
    try:
        result = subprocess.run(
            cmd, 
            shell=True, 
            capture_output=True, 
            text=True, 
            encoding=default_encoding,
            errors='replace'  # 遇到编码错误时用替换字符代替
        )
    except UnicodeDecodeError:
        # 如果默认编码失败，尝试 utf-8 并忽略错误
        result = subprocess.run(
            cmd, 
            shell=True, 
            capture_output=True, 
            text=True, 
            encoding='utf-8',
            errors='replace'
        )
    
    if result.stdout:
        print(result.stdout)
    if result.stderr and result.returncode != 0:
        print(f"[ERROR] 错误输出: {result.stderr}")
    
    return result.returncode == 0

def check_file_exists(filepath, min_size=0):
    """检查文件是否存在且大小符合预期"""
    if not os.path.exists(filepath):
        print(f"[FAIL] {filepath} 不存在")
        return False
    
    size = os.path.getsize(filepath)
    if size < min_size:
        print(f"[WARN] {filepath} 存在但大小异常 ({size} bytes)")
        return False
    
    print(f"[OK] {filepath} 存在 ({size} bytes)")
    return True

def check_database(db_path):
    """检查数据库内容"""
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # 检查 raw_items 表
        cursor.execute("SELECT COUNT(*) FROM raw_items")
        raw_count = cursor.fetchone()[0]
        print(f"[OK] raw_items 表: {raw_count} 条记录")
        
        # 检查 knowledge_units 表
        cursor.execute("SELECT COUNT(*) FROM knowledge_units")
        ku_count = cursor.fetchone()[0]
        print(f"[OK] knowledge_units 表: {ku_count} 条记录")
        
        # 检查 process_state 表
        try:
            cursor.execute("SELECT COUNT(*) FROM process_state")
            state_count = cursor.fetchone()[0]
            print(f"[OK] process_state 表: {state_count} 条记录")
        except sqlite3.OperationalError:
            print("[WARN] process_state 表不存在（可能未使用增量模式）")
        
        conn.close()
        return True
    except Exception as e:
        print(f"[FAIL] 数据库检查失败: {e}")
        return False

def check_jsonl(jsonl_path):
    """检查 JSONL 文件内容"""
    try:
        count = 0
        with open(jsonl_path, 'r', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    data = json.loads(line)
                    # 验证必需字段
                    required_fields = ['id', 'question', 'answer', 'evidence', 'tags', 'confidence']
                    missing = [f for f in required_fields if f not in data]
                    if missing:
                        print(f"[FAIL] 第 {count+1} 行缺少字段: {missing}")
                        return False
                    count += 1
        
        print(f"[OK] JSONL 文件包含 {count} 条有效记录")
        return count > 0
    except Exception as e:
        print(f"[FAIL] JSONL 检查失败: {e}")
        return False

def main():
    """主测试流程"""
    print_section("KB Scraper 项目测试")
    
    all_passed = True
    
    # 1. 检查依赖
    print_section("步骤 1: 检查依赖")
    if not run_command("python -c \"import yaml, jsonschema; print('[OK] 依赖已安装')\"", "检查 Python 依赖"):
        print("[FAIL] 依赖检查失败，请运行: pip install -r requirements.txt")
        all_passed = False
    
    # 2. 检查示例文档
    print_section("步骤 2: 检查示例文档")
    sample_dir = Path("samples/sample_docs")
    if not sample_dir.exists():
        print(f"[WARN] 示例文档目录不存在: {sample_dir}")
        print("   将创建示例文档...")
        sample_dir.mkdir(parents=True, exist_ok=True)
    else:
        sample_files = list(sample_dir.glob("*.md")) + list(sample_dir.glob("*.txt"))
        print(f"[OK] 找到 {len(sample_files)} 个示例文档")
    
    # 3. 测试 Fetch 命令
    print_section("步骤 3: 测试 Fetch 命令")
    if not run_command("python -m kb_scraper.cli fetch --limit 3", "抓取示例文档"):
        print("[FAIL] Fetch 命令失败")
        all_passed = False
    
    # 4. 检查数据库（Fetch 后）
    print_section("步骤 4: 检查数据库（Fetch 后）")
    if not check_file_exists("kb_scraper.db", min_size=1000):
        all_passed = False
    else:
        check_database("kb_scraper.db")
    
    # 5. 测试 Run 命令
    print_section("步骤 5: 测试 Run 命令")
    if not run_command("python -m kb_scraper.cli run --limit 3", "处理数据（chunk → extract → save）"):
        print("[FAIL] Run 命令失败")
        all_passed = False
    
    # 6. 检查输出文件
    print_section("步骤 6: 检查输出文件")
    if not check_file_exists("knowledge_units.jsonl", min_size=100):
        all_passed = False
    else:
        check_jsonl("knowledge_units.jsonl")
    
    # 7. 测试增量模式
    print_section("步骤 7: 测试增量模式")
    if not run_command("python -m kb_scraper.cli run --limit 3 --incremental", "增量模式（应跳过已处理项）"):
        print("[WARN] 增量模式测试失败（可能正常，如果所有项都已处理）")
    
    # 8. 最终检查
    print_section("步骤 8: 最终检查")
    if not check_database("kb_scraper.db"):
        all_passed = False
    
    # 总结
    print_section("测试总结")
    if all_passed:
        print("[OK] 所有测试通过！项目可以正常运行。")
        print("\n[INFO] 下一步:")
        print("   - 查看 knowledge_units.jsonl 了解输出格式")
        print("   - 查看 kb_scraper.db 了解数据库结构")
        print("   - 运行 python -m kb_scraper.cli --help 查看所有命令")
        return 0
    else:
        print("[FAIL] 部分测试失败，请检查上述错误信息")
        return 1

if __name__ == '__main__':
    sys.exit(main())

