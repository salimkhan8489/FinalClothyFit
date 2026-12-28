"""One-time import of existing GenFit JSON data into MongoDB.
Run: python migrate_json_to_mongodb.py
Existing non-empty collections are never overwritten.
"""
import json, os
from pathlib import Path
from pymongo import MongoClient
from dotenv import load_dotenv
load_dotenv()
uri=os.environ.get("MONGODB_URI", "").strip()
if not uri:
    raise SystemExit("Set MONGODB_URI in .env before migrating.")
root=Path(__file__).resolve().parent
db=MongoClient(uri, serverSelectionTimeoutMS=10000)[os.environ.get("MONGODB_DATABASE", "genfit")]

def load(name, default):
    try: return json.loads((root/name).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError): return default

def import_list(collection, values, key):
    col=db[collection]
    if col.count_documents({}):
        print(f"SKIP {collection}: already contains data")
        return
    docs=[]
    for i,item in enumerate(values):
        item=dict(item); item["_id"]=str(item.get(key) or item.get("id") or i); docs.append(item)
    if docs: col.insert_many(docs)
    print(f"Imported {len(docs)} {collection}")

products=load("products.json",{}).get("products",[])
customers=load("customers.json",{}).get("customers",{})
orders_data=load("orders.json",{})
orders=orders_data.get("orders",[]) if isinstance(orders_data,dict) else orders_data
settings=load("site_settings.json",{})
reviews=load("reviews.json",{}).get("reviews",[])
videos=load("videos.json",{}).get("videos",[])
import_list("products",products,"id")
import_list("customers",list(customers.values()),"mobile")
import_list("orders",orders,"order_id")
import_list("reviews",reviews,"id")
import_list("videos",videos,"id")
if not db.site_settings.count_documents({}):
    db.site_settings.replace_one({"_id":"main"},{"_id":"main",**settings},upsert=True)
    print("Imported site_settings")
else: print("SKIP site_settings: already contains data")
print("Migration finished. Keep a backup of your original JSON files until the site is verified.")
