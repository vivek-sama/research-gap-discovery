"""Opt-in, private retention of exact rejected HTTP bodies; never a trusted cache."""
import argparse
import base64
from contextlib import contextmanager
import ctypes
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from uuid import uuid4

from processing.records import ProcessingError
from .schema import CONTRACTS

MAX_BYTES = 1_000_000  # Whole JSON artifact, including metadata/base64 overhead.
MAX_FAILURES = 20
RETENTION_SECONDS = 7 * 24 * 60 * 60
KIND = 'rejected-paper-response-v1'
POLICY = 'unicode-whitespace-collapse-v1'
NAME = re.compile(r'failure-[a-f0-9]{32}\.json\Z')
HEX = re.compile(r'[a-f0-9]{64}\Z')
SAFE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
SECRET = re.compile(r'AIza[A-Za-z0-9_-]{25,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|'
                    r'\bBearer\s+[A-Za-z0-9._~+/-]{8,}|\b(?:GEMINI_API_KEY|x-goog-api-key|authorization|'
                    r'access_token|refresh_token|client_secret|password)\s*[=:]\s*\S+', re.I)
CREDENTIAL_KEYS = {'authorization','x-goog-api-key','x-api-key','api_key','apikey','api-key',
                   'access_token','refresh_token','client_secret','password','credentials',
                   'gemini_api_key','api_token','auth_token','token','secret','cookie','set-cookie','private_key'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode('utf-8')


def default_directory():
    if os.name == 'nt':
        base = os.environ.get('LOCALAPPDATA')
        if not base:raise ProcessingError('Private local application storage is unavailable.')
        return Path(base)/'ResearchGapDiscovery'/'diagnostics'/'rejected-paper-responses'
    return Path.home()/'.local'/'state'/'research-gap-discovery'/'rejected-paper-responses'


def credential_free(raw, secrets=()):
    """Screen only for safety; preserve originals or refuse the entire artifact."""
    try:text=raw.decode('utf-8')
    except UnicodeError:return False
    strings=[text];values=[]
    def inspect(value,depth=0):
        if depth>64:raise ValueError()
        if isinstance(value,dict):
            for key,item in value.items():
                name=key.lower().replace('-','_')
                if item and (name in {k.replace('-','_') for k in CREDENTIAL_KEYS}
                             or name.endswith(('_api_key','_access_token','_secret','_password'))):
                    raise ValueError()
                strings.append(key);inspect(item,depth+1)
        elif isinstance(value,list):
            for item in value:inspect(item,depth+1)
        elif isinstance(value,str):
            strings.append(value);values.append(value)
            if value.lstrip().startswith(('{','[')):
                try:nested=json.loads(value)
                except ValueError:pass
                else:inspect(nested,depth+1)
    try:
        try:value=json.loads(text.removeprefix('\ufeff'))
        except ValueError:value=None
        inspect(value)
    except (ValueError,RecursionError):return False
    # Joining also catches credentials split across provider text parts.
    combined=''.join(strings)+'\n'+''.join(values)
    # Security-only scan, including malformed JSON; original bytes stay untouched.
    unescaped=re.sub(r'\\u([0-9a-fA-F]{4})',lambda m:chr(int(m[1],16)),combined)
    combined+='\n'+unescaped
    variants=[v for s in secrets if s for v in (s,base64.b64encode(s.encode()).decode())]
    return not SECRET.search(combined) and not any(s in combined for s in variants)


def restrict_permissions(path):
    """Owner-only POSIX mode or a protected current-user Windows DACL."""
    if os.name != 'nt':
        if path.stat().st_uid != os.getuid():raise PermissionError()
        path.chmod(0o700);return
    result=subprocess.run(['whoami','/user','/fo','csv','/nh'],capture_output=True,text=True,
                          check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    sid=next(csv.reader(result.stdout.splitlines()))[1]
    if not re.fullmatch(r'S-\d+(?:-\d+)+',sid):raise PermissionError()
    adv=ctypes.WinDLL('advapi32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    descriptor=ctypes.c_void_p();dacl=ctypes.c_void_p();present=ctypes.c_int();defaulted=ctypes.c_int()
    convert=adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_void_p),ctypes.c_void_p]
    if not convert(f'D:P(A;OICI;FA;;;{sid})',1,ctypes.byref(descriptor),None):raise PermissionError()
    try:
        get=adv.GetSecurityDescriptorDacl
        get.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(ctypes.c_int)]
        if not get(descriptor,ctypes.byref(present),ctypes.byref(dacl),ctypes.byref(defaulted)) or not present.value:
            raise PermissionError()
        set_acl=adv.SetNamedSecurityInfoW
        set_acl.argtypes=[ctypes.c_wchar_p,ctypes.c_int,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p]
        set_acl.restype=ctypes.c_ulong
        if set_acl(str(path),1,0x80000004,None,None,dacl,None)!=0:raise PermissionError()
    finally:
        kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree(descriptor)


def safe_diagnostics(exc):
    result=[]
    if isinstance(exc,(ValueError,UnicodeError)):
        return [{'path':'$','category':'invalid_json'}]
    allowed_names={'research_objective','main_findings','limitations','future_research','gaps',
                   'text','evidence','evidence_span_ids','quote','page_number','question','kind','reason_unanswered',
                   'candidates','content','finishReason'}
    for item in getattr(exc,'diagnostics',[])[:64]:
        if not isinstance(item,dict):continue
        path=item.get('path');category=item.get('category')
        if (not isinstance(path,str) or len(path)>240 or not re.fullmatch(r'\$(?:\.[A-Za-z_]+|\[\d+\])*',path)
                or not set(re.findall(r'\.([A-Za-z_]+)',path))<=allowed_names
                or not isinstance(category,str) or not re.fullmatch(r'[a-z_]{1,60}',category)):
            continue
        row={'path':path,'category':category}
        for key in ('character_count','word_count','cited_page_number','supplied_page_characters'):
            n=item.get(key)
            if type(n) is int and 0<=n<=10_000_001:row[key]=n
        for key in ('quote_sha256','normalized_quote_sha256','supplied_page_text_sha256'):
            h=item.get(key)
            if isinstance(h,str) and HEX.fullmatch(h):row[key]=h
        result.append(row)
    return result or [{'path':'$','category':'response_validation'}]


def safe_metadata(value):
    fields={'paper_id','evidence_contract','execution_id','source_pdf_sha256',
            'source_extraction_sha256','requested_model','matching_policy'}
    return (isinstance(value,dict) and fields<=set(value)<=fields|{'request_body_sha256'}
        and all(isinstance(v,str) for v in value.values())
        and re.fullmatch(r'paper-[a-f0-9]{32}',value['paper_id'])
        and value['evidence_contract'] in CONTRACTS and SAFE_ID.fullmatch(value['execution_id'])
        and HEX.fullmatch(value['source_pdf_sha256']) and HEX.fullmatch(value['source_extraction_sha256'])
        and ('request_body_sha256' not in value or HEX.fullmatch(value['request_body_sha256']))
        and re.fullmatch(r'gemini-[A-Za-z0-9.-]{1,80}',value['requested_model'])
        and value['matching_policy']==POLICY)


class RejectedResponseStore:
    def __init__(self,directory=None,*,clock=time.time):
        self.directory=Path(directory) if directory is not None else default_directory()
        self.clock=clock

    def _root(self,create=False):
        path=self.directory.absolute()
        if str(path.anchor).startswith('\\\\'):
            raise ProcessingError('Network diagnostic storage is not allowed.')
        for part in (path,*path.parents):
            if (part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction())
                    or (part.exists() and part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        if os.name=='nt' else False)):
                raise ProcessingError('Diagnostic links/reparse points are not allowed.')
            if (part/'.git').exists() or any(token in part.name.lower() for token in ('onedrive','dropbox','google drive','icloud')):
                raise ProcessingError('Diagnostics must stay outside repositories and synchronized folders.')
        path=path.resolve()
        for name in ('OneDrive','OneDriveConsumer','OneDriveCommercial'):
            if os.environ.get(name) and path.is_relative_to(Path(os.environ[name]).resolve()):
                raise ProcessingError('Synchronized diagnostic storage is not allowed.')
        if create:path.mkdir(parents=True,exist_ok=True,mode=0o700)
        if path.exists():restrict_permissions(path)
        return path

    @contextmanager
    def _locked(self,create=False):
        root=self._root(create)
        if not root.exists():yield None;return
        lock=root/'.capture.lock'
        fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            os.close(fd);yield root
        finally:lock.unlink()

    def _read(self,path):
        info=path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX_BYTES
                or path.is_symlink() or (os.name=='nt' and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            raise ValueError()
        record=json.loads(path.read_bytes())
        manifest=record.pop('manifest_sha256')
        if (record.get('kind')!=KIND or record.get('artifact_id')+'.json'!=path.name
                or record.get('trusted') is not False or record.get('researcher_approved') is not False
                or type(record.get('created_at')) is not int or type(record.get('expires_at')) is not int
                or record['expires_at']-record['created_at']!=RETENTION_SECONDS
                or manifest!=sha(encoded(record))):raise ValueError()
        raw=base64.b64decode(record['response_base64'],validate=True)
        if sha(raw)!=record['response_sha256']:raise ValueError()
        return record,raw

    def _cleanup(self,root):
        removed=0
        for path in root.iterdir():
            if not NAME.fullmatch(path.name):continue
            try:record,_=self._read(path)
            except (OSError,ValueError,KeyError,TypeError):continue
            if record['expires_at']<=self.clock():
                path.unlink();removed+=1
        return removed

    def cleanup(self):
        with self._locked() as root:return self._cleanup(root) if root else 0

    def save(self,raw,metadata,exc,*,secrets=()):
        """Never raise a storage exception into the original validation path."""
        try:
            self.cleanup()  # Expiry also runs when the new response is too large/unsafe to retain.
            if not isinstance(raw,bytes) or len(raw)>MAX_BYTES:return {'status':'size_exceeded'}
            if not safe_metadata(metadata):return {'status':'metadata_rejected'}
            if not credential_free(raw,secrets):return {'status':'credential_excluded'}
            created=int(self.clock());ident='failure-'+uuid4().hex
            category='invalid_json' if isinstance(exc,(ValueError,UnicodeError)) else getattr(exc,'code','response_validation')
            if category not in {'invalid_json','invalid_citations','response_validation','truncated_response','incomplete_response'}:
                category='response_validation'
            record={'kind':KIND,'artifact_id':ident,'trusted':False,'researcher_approved':False,
                'created_at':created,'expires_at':created+RETENTION_SECONDS,'metadata':metadata,
                'error_category':category,'diagnostics':safe_diagnostics(exc),
                'response_sha256':sha(raw),'response_base64':base64.b64encode(raw).decode('ascii')}
            record['manifest_sha256']=sha(encoded(record));data=encoded(record)
            if len(data)>MAX_BYTES:return {'status':'size_exceeded'}
            if not credential_free(data,secrets):return {'status':'credential_excluded'}
            with self._locked(create=True) as root:
                self._cleanup(root)
                if sum(bool(NAME.fullmatch(p.name)) for p in root.iterdir())>=MAX_FAILURES:
                    return {'status':'capacity_reached'}
                target=root/(ident+'.json');fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                try:
                    with os.fdopen(fd,'wb') as file:
                        file.write(data);file.flush();os.fsync(file.fileno())
                except BaseException:
                    target.unlink(missing_ok=True);raise
            return {'status':'saved','artifact_id':ident}
        except FileExistsError:return {'status':'storage_busy'}
        except Exception:return {'status':'storage_failed'}

    def load(self,artifact_id):
        """Private inspection only: returns metadata and original bytes, never approvals."""
        if not isinstance(artifact_id,str) or not NAME.fullmatch(artifact_id+'.json'):
            raise ProcessingError('Invalid diagnostic artifact identifier.')
        try:
            with self._locked() as root:
                if root is None:raise ValueError()
                self._cleanup(root);record,raw=self._read(root/(artifact_id+'.json'))
                if not credential_free(raw):raise ValueError()
                return record,raw
        except (OSError,ValueError,KeyError,TypeError):
            raise ProcessingError('Diagnostic is expired, unavailable or failed integrity checks.') from None


class CaptureExecution:
    """Explicit per-analyze opt-in; contains no approval or network capability."""
    def __init__(self,execution_id,*,store=None):
        if not isinstance(execution_id,str) or not SAFE_ID.fullmatch(execution_id):
            raise ProcessingError('Use a bounded diagnostic execution identifier.')
        self.execution_id=execution_id;self.store=store if store is not None else RejectedResponseStore()

    def bind(self,paper_id,contract,extraction,model,api_key):
        if (not re.fullmatch(r'paper-[a-f0-9]{32}',paper_id) or contract not in CONTRACTS
                or not HEX.fullmatch(extraction['content_hash']) or not re.fullmatch(r'gemini-[A-Za-z0-9.-]{1,80}',model)):
            raise ProcessingError('Diagnostic source identity is invalid.')
        # Canonical hash uses the existing pilot's source-extraction convention.
        source_hash=sha(json.dumps(extraction['pages'],sort_keys=True,ensure_ascii=False).encode())
        metadata={'paper_id':paper_id,'evidence_contract':contract,'execution_id':self.execution_id,
            'source_pdf_sha256':extraction['content_hash'],'source_extraction_sha256':source_hash,
            'requested_model':model,'matching_policy':POLICY}
        return BoundCapture(self.store,metadata,api_key)


class BoundCapture:
    def __init__(self,store,metadata,api_key):
        self.store,self.metadata,self.api_key=store,metadata,api_key
        self.result={'status':'not_captured','reason':'no_original_HTTP_body_available'};self.called=False

    def request_identity(self,body):
        self.metadata['request_body_sha256']=sha(json.dumps(body,sort_keys=True,ensure_ascii=False).encode())

    def __call__(self,raw,exc):
        if self.called:return
        self.called=True
        try:self.result=self.store.save(raw,self.metadata,exc,secrets=(self.api_key,))
        except Exception:self.result={'status':'storage_failed'}


def main(argv=None):
    parser=argparse.ArgumentParser(description='Private rejected-paper diagnostics; no API or research-store access.')
    parser.add_argument('command',choices=['location','cleanup']);args=parser.parse_args(argv)
    try:
        store=RejectedResponseStore()
        if args.command=='location':result={'directory':str(store.directory),'capture_enabled':False}
        else:result={'expired_artifacts_removed':store.cleanup()}
        print(json.dumps(result));return 0
    except Exception:
        print(json.dumps({'status':'private_storage_unavailable'}));return 1


if __name__=='__main__':raise SystemExit(main())
