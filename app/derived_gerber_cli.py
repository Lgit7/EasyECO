"""Explicit local derived-archive creation/verification entry. No native process."""
import argparse,json
from pathlib import Path
from derived_gerber_fs46 import create_new,verify,fsha
def main():
    p=argparse.ArgumentParser(description='Create or verify a new auditable FS46 derivative; original capture is never modified.')
    p.add_argument('action',choices=('create','verify'));p.add_argument('--index',type=Path,required=True)
    p.add_argument('--raw-zip',type=Path,required=True);p.add_argument('--raw-receipt',type=Path,required=True)
    p.add_argument('--raw-receipt-sha256',required=True);p.add_argument('--derived-dir',type=Path,required=True)
    p.add_argument('--derived-receipt-sha256')
    q=p.parse_args()
    if q.action=='create':
        if q.derived_receipt_sha256:raise ValueError('cannot reuse a derivative during creation')
        out=create_new(q.index,q.raw_zip,q.raw_receipt,q.raw_receipt_sha256,q.derived_dir)
        ref=fsha(out/'derivation-receipt.json')
    else:
        out=q.derived_dir;ref=q.derived_receipt_sha256
        if not ref:raise ValueError('explicit trusted derivative receipt SHA256 required')
    z,r=verify(q.index,q.raw_zip,q.raw_receipt,q.raw_receipt_sha256,out,ref)
    print(json.dumps(dict(status='derivative_verified_not_manufacturing_approval',derived_receipt_sha256=ref,derived_archive_sha256=r['derived_archive_sha256'],raw_archive_sha256=r['raw_archive_sha256'],raw_receipt_sha256=r['raw_receipt_sha256'],removed={k:len(v['removed']) for k,v in r['members'].items()}),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
