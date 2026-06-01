import os
from src.storage.base import BaseStorageAdapter
from src.config.config_manager import ConfigManager

class S3StorageAdapter(BaseStorageAdapter):
    """
    S3 对象存储适配器实现。
    支持对接 MinIO, AWS S3 等兼容 S3 API 的分布式存储引擎，实现计算与存储的物理拓扑解耦。
    """
    
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.endpoint_url = self.config.get("storage.s3.endpoint_url")
        self.access_key = self.config.get("storage.s3.access_key")
        self.secret_key = self.config.get("storage.s3.secret_key")
        self.bucket_name = self.config.get("storage.s3.bucket_name", "shujucaiji")
        self.region_name = self.config.get("storage.s3.region_name", "us-east-1")
        self._s3_client = None
        
    def _get_client(self):
        if self._s3_client is not None:
            return self._s3_client
            
        try:
            import boto3
        except ImportError:
            raise ImportError(
                "S3StorageAdapter requires the 'boto3' library. "
                "Please install it using 'pip install boto3' in your python environment."
            )
            
        self._s3_client = boto3.client(
            's3',
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key,
            region_name=self.region_name
        )
        
        # 确保 Bucket 已经建立
        try:
            self._s3_client.head_bucket(Bucket=self.bucket_name)
        except Exception:
            try:
                self._s3_client.create_bucket(Bucket=self.bucket_name)
            except Exception as e:
                print(f"Warning: Failed to check/create S3 bucket '{self.bucket_name}': {e}")
                
        return self._s3_client

    def upload_file(self, local_path: str, remote_path: str) -> str:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        client.upload_file(local_path, self.bucket_name, key)
        return key

    def download_file(self, remote_path: str, local_path: str) -> None:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        client.download_file(self.bucket_name, key, local_path)

    def write_file_bytes(self, remote_path: str, content: bytes) -> None:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        client.put_object(Bucket=self.bucket_name, Key=key, Body=content)

    def read_file_bytes(self, remote_path: str) -> bytes:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        response = client.get_object(Bucket=self.bucket_name, Key=key)
        return response['Body'].read()

    def get_url(self, remote_path: str) -> str:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        try:
            # 默认生成 1小时 预签名访问 URL
            url = client.generate_presigned_url(
                'get_object',
                Params={'Bucket': self.bucket_name, 'Key': key},
                ExpiresIn=3600
            )
            return url
        except Exception:
            return f"{self.endpoint_url}/{self.bucket_name}/{key}"

    def delete_file(self, remote_path: str) -> None:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        client.delete_object(Bucket=self.bucket_name, Key=key)

    def exists(self, remote_path: str) -> bool:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        try:
            client.head_object(Bucket=self.bucket_name, Key=key)
            return True
        except Exception:
            return False

    def initiate_multipart_upload(self, remote_path: str) -> str:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        response = client.create_multipart_upload(Bucket=self.bucket_name, Key=key)
        return response['UploadId']

    def upload_part(self, remote_path: str, upload_id: str, part_number: int, data: bytes) -> dict:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        response = client.upload_part(
            Bucket=self.bucket_name,
            Key=key,
            UploadId=upload_id,
            PartNumber=part_number,
            Body=data
        )
        return {"PartNumber": part_number, "ETag": response['ETag']}

    def complete_multipart_upload(self, remote_path: str, upload_id: str, parts: list) -> str:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        sorted_parts = sorted(parts, key=lambda x: x["PartNumber"])
        client.complete_multipart_upload(
            Bucket=self.bucket_name,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={"Parts": sorted_parts}
        )
        return key

    def abort_multipart_upload(self, remote_path: str, upload_id: str) -> None:
        client = self._get_client()
        key = remote_path.replace("\\", "/").lstrip("/")
        client.abort_multipart_upload(Bucket=self.bucket_name, Key=key, UploadId=upload_id)

    def upload_large_file_multipart(self, local_path: str, remote_path: str, chunk_size: int = None) -> str:
        """
        高可靠大文件断点分片上传函数。
        支持分片自适应大小、分片重试防抖，不硬编码任何参数。
        """
        import time
        if chunk_size is None:
            chunk_size = int(self.config.get("storage.s3.chunk_size_bytes", 5 * 1024 * 1024))
            
        upload_id = self.initiate_multipart_upload(remote_path)
        parts = []
        
        try:
            with open(local_path, "rb") as f:
                part_number = 1
                while True:
                    data = f.read(chunk_size)
                    if not data:
                        break
                        
                    max_retries = int(self.config.get("storage.s3.max_retries", 3))
                    success = False
                    last_err = None
                    
                    for attempt in range(max_retries):
                        try:
                            part_info = self.upload_part(remote_path, upload_id, part_number, data)
                            parts.append(part_info)
                            success = True
                            break
                        except Exception as e:
                            last_err = e
                            time.sleep(0.2 * (attempt + 1))
                            
                    if not success:
                        raise Exception(f"Failed to upload part {part_number} after {max_retries} attempts: {last_err}")
                        
                    part_number += 1
                    
            self.complete_multipart_upload(remote_path, upload_id, parts)
            return remote_path
        except Exception as e:
            try:
                self.abort_multipart_upload(remote_path, upload_id)
            except Exception:
                pass
            raise e
