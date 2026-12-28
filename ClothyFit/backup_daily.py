"""Create a ClothyFit data + uploads backup. Schedule this script once daily."""
from app import create_backup

if __name__ == "__main__":
    archive = create_backup()
    print(f"ClothyFit backup created: {archive}")
