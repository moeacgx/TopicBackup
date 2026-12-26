import hashlib
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

try:
    from PIL import Image, PngImagePlugin
except Exception:  # pragma: no cover - Pillow 缺失时安全降级
    Image = None
    PngImagePlugin = None


logger = logging.getLogger(__name__)

# 限制单张图片解码内存，超过阈值时保留原文件。
MAX_IMAGE_PIXELS = 16_000_000
# WebP 等格式会在 Image.open 阶段读取整个文件，先按文件字节数拦截。
MAX_IMAGE_FILE_BYTES = 16 * 1024 * 1024
FFMPEG_TIMEOUT_SECONDS = 60
FFMPEG_STDERR_SNIPPET_BYTES = 300
GIF_HEADER_SIZE = 13
GIF_COPY_CHUNK_SIZE = 1024 * 1024


class MediaMutationService:
    @staticmethod
    def should_mutate(message: Any) -> bool:
        if getattr(message, "photo", None):
            return True

        document = getattr(getattr(message, "media", None), "document", None)
        mime_type = str(getattr(document, "mime_type", "") or "").lower()
        if mime_type.startswith("image/"):
            return True
        if mime_type.startswith("video/"):
            return True
        if mime_type.startswith("audio/"):
            return True
        return bool(getattr(message, "video", False) or getattr(message, "audio", False) or getattr(message, "voice", False))

    def mutate_file_md5(self, *, file_path: str, message: Any, work_dir: str) -> str:
        source_path = Path(file_path)
        if not source_path.exists() or not self.should_mutate(message):
            return str(source_path)

        if self._is_image_message(message):
            mutated = self._mutate_image(source_path=source_path, work_dir=Path(work_dir))
            return str(mutated or source_path)

        if self._is_av_message(message):
            mutated = self._mutate_av(source_path=source_path, work_dir=Path(work_dir))
            return str(mutated or source_path)

        return str(source_path)

    @staticmethod
    def _is_image_message(message: Any) -> bool:
        if getattr(message, "photo", None):
            return True
        document = getattr(getattr(message, "media", None), "document", None)
        mime_type = str(getattr(document, "mime_type", "") or "").lower()
        return mime_type.startswith("image/")

    @staticmethod
    def _is_av_message(message: Any) -> bool:
        document = getattr(getattr(message, "media", None), "document", None)
        mime_type = str(getattr(document, "mime_type", "") or "").lower()
        if mime_type.startswith("video/") or mime_type.startswith("audio/"):
            return True
        return bool(getattr(message, "video", False) or getattr(message, "audio", False) or getattr(message, "voice", False))

    @staticmethod
    def _build_mutation_token(source_path: Path) -> str:
        digest = hashlib.md5(f"{source_path.name}:{source_path.stat().st_size}".encode("utf-8"), usedforsecurity=False)
        return digest.hexdigest()

    @staticmethod
    def _remove_file(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _is_gif_file(source_path: Path) -> bool:
        try:
            with source_path.open("rb") as handle:
                return handle.read(6) in {b"GIF87a", b"GIF89a"}
        except OSError:
            return False

    def _mutate_gif(self, *, source_path: Path, work_dir: Path) -> Path | None:
        """流式插入 GIF 注释扩展块，不解码帧，也不破坏动画数据。"""
        token = self._build_mutation_token(source_path)
        output_path = work_dir / f"{source_path.stem}_md5{source_path.suffix.lower()}"
        success = False
        try:
            with source_path.open("rb") as src:
                header = src.read(GIF_HEADER_SIZE)
                if len(header) != GIF_HEADER_SIZE or header[:6] not in {b"GIF87a", b"GIF89a"}:
                    return None

                packed = header[10]
                gct_size = 3 * (1 << ((packed & 0x07) + 1)) if packed & 0x80 else 0
                if source_path.stat().st_size < GIF_HEADER_SIZE + gct_size:
                    return None

                token_bytes = token.encode("ascii")
                with output_path.open("wb") as dst:
                    # 注释扩展块属于 GIF89a，必要时把 GIF87a 头部升级为兼容的 GIF89a。
                    dst.write(b"GIF89a" + header[6:])
                    if gct_size > 0:
                        gct_data = src.read(gct_size)
                        if len(gct_data) != gct_size:
                            raise RuntimeError("GIF 全局颜色表不完整")
                        dst.write(gct_data)

                    # Comment Extension 位于全局颜色表之后，原样流式复制剩余帧。
                    dst.write(b"\x21\xfe" + bytes((len(token_bytes),)) + token_bytes + b"\x00")
                    shutil.copyfileobj(src, dst, GIF_COPY_CHUNK_SIZE)

            if output_path.exists() and output_path.stat().st_size > 0:
                success = True
                return output_path
            return None
        except Exception as exc:
            logger.warning("GIF MD5 改写失败，保留原文件: path=%s reason=%s", source_path, exc)
            return None
        finally:
            if not success:
                self._remove_file(output_path)

    def _mutate_image(self, *, source_path: Path, work_dir: Path) -> Path | None:
        if self._is_gif_file(source_path):
            return self._mutate_gif(source_path=source_path, work_dir=work_dir)

        if Image is None:
            return None
        try:
            source_size = source_path.stat().st_size
        except OSError:
            return None
        if source_size > MAX_IMAGE_FILE_BYTES:
            logger.info(
                "图片文件超过 MD5 改写字节上限，保留原文件: path=%s size=%s",
                source_path,
                source_size,
            )
            return None

        token = self._build_mutation_token(source_path)
        output_path = work_dir / f"{source_path.stem}_md5{source_path.suffix.lower()}"
        success = False
        try:
            with Image.open(source_path) as image:
                # 非 GIF 动画格式保留原文件，避免只写出首帧而破坏动画。
                if getattr(image, "is_animated", False):
                    return None

                width, height = image.size
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    logger.info(
                        "图片像素超过 MD5 改写上限，保留原文件: path=%s size=%sx%s",
                        source_path,
                        width,
                        height,
                    )
                    return None

                fmt = (image.format or source_path.suffix.lstrip(".") or "").upper()
                if fmt in {"JPEG", "JPG"}:
                    save_kwargs: dict[str, Any] = {
                        "format": "JPEG",
                        "quality": 95,
                        "optimize": False,
                        "comment": token.encode("utf-8"),
                    }
                    exif = image.info.get("exif")
                    if exif:
                        save_kwargs["exif"] = exif
                    image.save(output_path, **save_kwargs)
                elif fmt == "PNG":
                    png_info = PngImagePlugin.PngInfo() if PngImagePlugin is not None else None
                    if png_info is not None:
                        png_info.add_text("comment", token)
                    image.save(output_path, format="PNG", pnginfo=png_info)
                elif fmt == "WEBP":
                    image.save(output_path, format="WEBP", quality=95, method=6)
                else:
                    return None

            if output_path.exists() and output_path.stat().st_size > 0:
                success = True
                return output_path
            return None
        except Exception as exc:
            logger.warning("图片 MD5 改写失败，保留原文件: path=%s reason=%s", source_path, exc)
            return None
        finally:
            if not success:
                self._remove_file(output_path)

    @staticmethod
    def _read_log_snippet(path: Path) -> str:
        try:
            with path.open("rb") as handle:
                return handle.read(FFMPEG_STDERR_SNIPPET_BYTES).decode("utf-8", errors="ignore")
        except OSError:
            return ""

    def _mutate_av(self, *, source_path: Path, work_dir: Path) -> Path | None:
        if not shutil.which("ffmpeg"):
            return None

        token = self._build_mutation_token(source_path)
        output_path = work_dir / f"{source_path.stem}_md5{source_path.suffix.lower()}"
        log_path = work_dir / f"{source_path.stem}_md5_ffmpeg.log"
        command = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source_path),
            "-map",
            "0",
            "-c",
            "copy",
            "-metadata",
            f"comment={token}",
        ]
        if source_path.suffix.lower() in {".mp4", ".m4v", ".mov"}:
            command.extend(["-movflags", "+faststart"])
        command.append(str(output_path))

        success = False
        try:
            try:
                with log_path.open("wb") as log_file:
                    result = subprocess.run(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=log_file,
                        timeout=FFMPEG_TIMEOUT_SECONDS,
                        check=False,
                    )
            except Exception as exc:
                logger.warning("音视频 MD5 改写失败，保留原文件: path=%s reason=%s", source_path, exc)
                return None

            if result.returncode != 0:
                logger.warning(
                    "音视频 MD5 改写失败，保留原文件: path=%s returncode=%s stderr=%s",
                    source_path,
                    result.returncode,
                    self._read_log_snippet(log_path),
                )
                return None

            if output_path.exists() and output_path.stat().st_size > 0:
                success = True
                return output_path
            return None
        finally:
            self._remove_file(log_path)
            if not success:
                self._remove_file(output_path)
