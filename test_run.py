"""快速测试脚本 - 验证完整流程"""
import subprocess
import sys
import os

def run_command(cmd):
    """运行命令并显示输出"""
    print(f"\n{'='*60}")
    print(f"执行: {cmd}")
    print('='*60)
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding='utf-8')
    print(result.stdout)
    if result.stderr:
        print("错误输出:", result.stderr)
    return result.returncode == 0

def main():
    """主测试流程"""
    print("KB Scraper 完整流程测试")
    print("="*60)
    
    # 1. Fetch
    if not run_command("python -m kb_scraper.cli fetch --limit 3"):
        print("❌ Fetch 失败")
        sys.exit(1)
    
    # 2. Run
    if not run_command("python -m kb_scraper.cli run --limit 3"):
        print("❌ Run 失败")
        sys.exit(1)
    
    # 3. 检查输出文件
    files_to_check = ['kb_scraper.db', 'knowledge_units.jsonl']
    print(f"\n{'='*60}")
    print("检查输出文件:")
    print('='*60)
    for file in files_to_check:
        if os.path.exists(file):
            size = os.path.getsize(file)
            print(f"✅ {file} ({size} bytes)")
        else:
            print(f"❌ {file} 不存在")
    
    print("\n✅ 测试完成！")

if __name__ == '__main__':
    main()

