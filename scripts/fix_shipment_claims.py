# -*- coding: utf-8 -*-
import sqlite3
import sys

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

db_path = r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db"
conn = sqlite3.connect(db_path)
cur = conn.cursor()

print("1. Deleting zombie duplicate rows (vendor_type = '풀필먼트')...")
cur.execute("DELETE FROM shipment_claims WHERE vendor_type = '풀필먼트'")
deleted_cnt = cur.rowcount
print(f"   Deleted {deleted_cnt} zombie rows.")

print("2. Normalizing shipment claim wording synonyms...")
cur.execute("""
    UPDATE shipment_claims
    SET claim_type = '저단가반송'
    WHERE claim_type IN ('저단가반송', '저단가 반송', '저단가', '운임비불만', '운임비 불만', '운임비', '운임불만')
""")
print(f"   Updated {cur.rowcount} rows to '저단가반송'.")
cur.execute("UPDATE shipment_claims SET claim_type = '주소오류' WHERE REPLACE(TRIM(claim_type), ' ', '') = '주소오기재'")
cur.execute("UPDATE shipment_claims SET claim_type = '출입불가반송' WHERE REPLACE(TRIM(claim_type), ' ', '') = '출입불가'")
cur.execute("UPDATE shipment_claims SET claim_type = '송장탈거' WHERE REPLACE(TRIM(claim_type), ' ', '') IN ('송장탈거반송', '송장분실')")

conn.commit()

print("\n=== Current Claim Types in shipment_claims ===")
cur.execute("""
    SELECT vendor_type, claim_type, count(*)
    FROM shipment_claims
    GROUP BY vendor_type, claim_type
    ORDER BY vendor_type, count(*) DESC
""")
for r in cur.fetchall():
    print(r)

conn.close()
