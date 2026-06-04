from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from botocore.exceptions import ClientError
from deepagents.backends.protocol import BackendProtocol
from deepagents.backends.protocol import EditResult
from deepagents.backends.protocol import FileDownloadResponse
from deepagents.backends.protocol import FileInfo
from deepagents.backends.protocol import FileUploadResponse
from deepagents.backends.protocol import GlobResult
from deepagents.backends.protocol import GrepMatch
from deepagents.backends.protocol import GrepResult
from deepagents.backends.protocol import LsResult
from deepagents.backends.protocol import ReadResult
from deepagents.backends.protocol import WriteResult
from deepagents.backends.state import StateBackend
from deepagents.backends.utils import create_file_data
from deepagents.backends.utils import file_data_to_string
from deepagents.backends.utils import perform_string_replacement
from deepagents.backends.utils import slice_read_response
from deepagents.backends.utils import validate_path

_DURABLE_ROOT_FILES = frozenset({"/MEMORY.md", "/history_achievement.md"})
_DURABLE_DIRECTORIES = (
    "/conversation_history/",
    "/skills/",
)


class HabitTrackerRuntimeBackend(BackendProtocol):
    """Routes durable habit-tracker files to S3 and scratch files to state."""

    def __init__(
        self,
        *,
        s3_client: Any,
        bucket_name: str,
        key_prefix: str,
        state_backend: StateBackend | None = None,
    ) -> None:
        self.s3_client = s3_client
        self.bucket_name = bucket_name
        normalized_prefix = key_prefix.strip("/")
        self.key_prefix = "" if not normalized_prefix else f"{normalized_prefix}/"
        self.state_backend = state_backend or StateBackend()

    def ls(self, path: str) -> LsResult:
        normalized_path = validate_path(path)
        if normalized_path == "/":
            state_entries = self.state_backend.ls("/").entries or []
            entries_by_path = {entry["path"]: dict(entry) for entry in state_entries}
            for durable_entry in self._list_root_entries():
                entries_by_path[durable_entry["path"]] = durable_entry
            return LsResult(entries=sorted(entries_by_path.values(), key=lambda entry: entry["path"]))

        durable_directory = self._durable_directory_for_path(normalized_path)
        if durable_directory is not None:
            return LsResult(entries=self._list_directory_entries(durable_directory, normalized_path))

        return self.state_backend.ls(normalized_path)

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        normalized_path = validate_path(file_path)
        if not self._is_durable_file(normalized_path):
            return self.state_backend.read(normalized_path, offset=offset, limit=limit)

        file_data = self._read_durable_file_data(normalized_path)
        if isinstance(file_data, ReadResult):
            return file_data

        sliced_content = slice_read_response(file_data, offset, limit)
        if isinstance(sliced_content, ReadResult):
            return sliced_content

        result_file_data = dict(file_data)
        result_file_data["content"] = sliced_content
        return ReadResult(file_data=result_file_data)

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None) -> GrepResult:
        normalized_path = validate_path(path or "/")
        durable_matches: list[GrepMatch] = []
        state_matches: list[GrepMatch] = []

        if normalized_path == "/":
            state_matches = self.state_backend.grep(pattern, path="/", glob=glob).matches or []
            durable_matches = self._grep_durable_paths(pattern=pattern, path="/", glob=glob)
            return GrepResult(matches=sorted(state_matches + durable_matches, key=lambda match: (match["path"], match["line"])))

        if self._path_targets_durable_space(normalized_path):
            return GrepResult(matches=self._grep_durable_paths(pattern=pattern, path=normalized_path, glob=glob))

        return self.state_backend.grep(pattern, path=normalized_path, glob=glob)

    def glob(self, pattern: str, path: str = "/") -> GlobResult:
        normalized_path = validate_path(path)
        if normalized_path == "/":
            state_matches = self.state_backend.glob(pattern, path="/").matches or []
            durable_matches = self._glob_durable_paths(pattern=pattern, path="/")
            matches_by_path = {match["path"]: dict(match) for match in state_matches}
            for durable_match in durable_matches:
                matches_by_path[durable_match["path"]] = durable_match
            return GlobResult(matches=sorted(matches_by_path.values(), key=lambda match: match["path"]))

        if self._path_targets_durable_space(normalized_path):
            return GlobResult(matches=self._glob_durable_paths(pattern=pattern, path=normalized_path))

        return self.state_backend.glob(pattern, path=normalized_path)

    def write(self, file_path: str, content: str) -> WriteResult:
        normalized_path = validate_path(file_path)
        if not self._is_durable_file(normalized_path):
            return self.state_backend.write(normalized_path, content)

        if self._path_exists_in_s3(normalized_path):
            return WriteResult(error=f"Error: File '{normalized_path}' already exists")

        self._put_object(normalized_path, content)
        return WriteResult(path=normalized_path)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        normalized_path = validate_path(file_path)
        if not self._is_durable_file(normalized_path):
            return self.state_backend.edit(normalized_path, old_string, new_string, replace_all)

        file_data = self._read_durable_file_data(normalized_path)
        if isinstance(file_data, ReadResult):
            return EditResult(error=file_data.error)

        replacement = perform_string_replacement(
            file_data_to_string(file_data),
            old_string,
            new_string,
            replace_all=replace_all,
        )
        if isinstance(replacement, str):
            return EditResult(error=replacement)

        updated_content, occurrences = replacement
        self._put_object(normalized_path, updated_content)
        return EditResult(path=normalized_path, occurrences=occurrences)

    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        responses: list[FileUploadResponse] = []
        for file_path, content in files:
            normalized_path = validate_path(file_path)
            if self._is_durable_file(normalized_path):
                if self._path_exists_in_s3(normalized_path):
                    responses.append(FileUploadResponse(path=normalized_path, error="invalid_path"))
                    continue
                self._put_bytes(normalized_path, content)
                responses.append(FileUploadResponse(path=normalized_path))
                continue

            write_result = self.state_backend.write(normalized_path, content.decode("utf-8"))
            responses.append(FileUploadResponse(path=normalized_path, error=write_result.error))
        return responses

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        responses: list[FileDownloadResponse] = []
        for file_path in paths:
            normalized_path = validate_path(file_path)
            if self._is_durable_file(normalized_path):
                file_data = self._read_durable_file_data(normalized_path)
                if isinstance(file_data, ReadResult):
                    responses.append(FileDownloadResponse(path=normalized_path, error="file_not_found"))
                    continue
                responses.append(
                    FileDownloadResponse(
                        path=normalized_path,
                        content=file_data_to_string(file_data).encode("utf-8"),
                    )
                )
                continue

            read_result = self.state_backend.read(normalized_path, offset=0, limit=2000)
            if read_result.error or read_result.file_data is None:
                responses.append(FileDownloadResponse(path=normalized_path, error="file_not_found"))
                continue
            responses.append(
                FileDownloadResponse(
                    path=normalized_path,
                    content=file_data_to_string(read_result.file_data).encode("utf-8"),
                )
            )
        return responses

    def _list_root_entries(self) -> list[FileInfo]:
        entries: list[FileInfo] = []
        for file_path in sorted(_DURABLE_ROOT_FILES):
            if self._path_exists_in_s3(file_path):
                entries.append({"path": file_path, "is_dir": False})
        for directory_path in _DURABLE_DIRECTORIES:
            if self._directory_has_any_keys(directory_path):
                entries.append({"path": directory_path, "is_dir": True})
        return entries

    def _list_directory_entries(self, durable_directory: str, normalized_path: str) -> list[FileInfo]:
        target_directory = durable_directory if normalized_path in {durable_directory, durable_directory.rstrip("/")} else normalized_path.rstrip("/") + "/"
        directory_prefix = self._s3_key_for_directory(target_directory)
        seen_directories: set[str] = set()
        entries: dict[str, FileInfo] = {}
        for key in self._list_keys(directory_prefix):
            relative_path = key[len(self.key_prefix) :]
            child = relative_path[len(target_directory.lstrip("/")) :]
            child = child.lstrip("/")
            if not child:
                continue
            if "/" in child:
                child_name = child.split("/", 1)[0]
                child_path = f"{target_directory}{child_name}/"
                if child_path not in seen_directories:
                    entries[child_path] = {"path": child_path, "is_dir": True}
                    seen_directories.add(child_path)
                continue
            child_path = f"{target_directory}{child}"
            entries[child_path] = {"path": child_path, "is_dir": False}
        return sorted(entries.values(), key=lambda entry: entry["path"])

    def _grep_durable_paths(self, *, pattern: str, path: str, glob: str | None) -> list[GrepMatch]:
        matches: list[GrepMatch] = []
        for candidate_path in self._iter_durable_file_paths(path):
            if glob is not None and not self._matches_glob(candidate_path, glob):
                continue
            file_data = self._read_durable_file_data(candidate_path)
            if isinstance(file_data, ReadResult):
                continue
            for line_number, line in enumerate(file_data_to_string(file_data).splitlines(), start=1):
                if pattern in line:
                    matches.append({"path": candidate_path, "line": line_number, "text": line})
        return matches

    def _glob_durable_paths(self, *, pattern: str, path: str) -> list[FileInfo]:
        matches: list[FileInfo] = []
        for candidate_path in self._iter_durable_file_paths(path):
            if self._matches_glob(candidate_path, pattern):
                matches.append({"path": candidate_path, "is_dir": False})
        return matches

    def _iter_durable_file_paths(self, path: str) -> list[str]:
        normalized_path = validate_path(path)
        if normalized_path in _DURABLE_ROOT_FILES:
            return [normalized_path] if self._path_exists_in_s3(normalized_path) else []

        candidate_paths: list[str] = []
        if normalized_path == "/":
            for file_path in sorted(_DURABLE_ROOT_FILES):
                if self._path_exists_in_s3(file_path):
                    candidate_paths.append(file_path)
            search_prefixes = _DURABLE_DIRECTORIES
        else:
            durable_directory = self._durable_directory_for_path(normalized_path)
            if durable_directory is None:
                return []
            search_prefixes = (normalized_path.rstrip("/") + "/",)

        for directory_prefix in search_prefixes:
            for key in self._list_keys(self._s3_key_for_directory(directory_prefix)):
                candidate_paths.append(f"/{key[len(self.key_prefix):]}")
        return sorted(dict.fromkeys(candidate_paths))

    def _read_durable_file_data(self, normalized_path: str) -> FileData | ReadResult:
        if not self._path_exists_in_s3(normalized_path):
            return ReadResult(error=f"Error: File '{normalized_path}' not found")
        try:
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=self._s3_key(normalized_path))
        except (ClientError, FileNotFoundError):
            return ReadResult(error=f"Error: File '{normalized_path}' not found")
        body = response["Body"].read()
        return create_file_data(body.decode("utf-8"))

    def _path_targets_durable_space(self, normalized_path: str) -> bool:
        return self._is_durable_file(normalized_path) or self._durable_directory_for_path(normalized_path) is not None

    def _is_durable_file(self, normalized_path: str) -> bool:
        if normalized_path in _DURABLE_ROOT_FILES:
            return True
        return self._durable_directory_for_path(normalized_path) is not None and not normalized_path.endswith("/")

    def _durable_directory_for_path(self, normalized_path: str) -> str | None:
        for directory_path in _DURABLE_DIRECTORIES:
            if normalized_path in {directory_path, directory_path.rstrip("/")}:
                return directory_path
            if normalized_path.startswith(directory_path):
                return directory_path
        return None

    def _directory_has_any_keys(self, directory_path: str) -> bool:
        return any(True for _ in self._list_keys(self._s3_key_for_directory(directory_path), limit=1))

    def _path_exists_in_s3(self, normalized_path: str) -> bool:
        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=self._s3_key(normalized_path))
        except (ClientError, FileNotFoundError):
            return False
        return True

    def _put_object(self, normalized_path: str, content: str) -> None:
        self._put_bytes(normalized_path, content.encode("utf-8"))

    def _put_bytes(self, normalized_path: str, content: bytes) -> None:
        self.s3_client.put_object(
            Bucket=self.bucket_name,
            Key=self._s3_key(normalized_path),
            Body=content,
            ContentType="text/plain; charset=utf-8",
        )

    def _s3_key_for_directory(self, directory_path: str) -> str:
        normalized_directory = directory_path.rstrip("/") + "/"
        return f"{self.key_prefix}{normalized_directory.lstrip('/')}"

    def _s3_key(self, normalized_path: str) -> str:
        return f"{self.key_prefix}{normalized_path.lstrip('/')}"

    def _list_keys(self, s3_prefix: str, limit: int | None = None) -> list[str]:
        paginator = self.s3_client.get_paginator("list_objects_v2")
        keys: list[str] = []
        for page in paginator.paginate(Bucket=self.bucket_name, Prefix=s3_prefix):
            for content in page.get("Contents", []):
                keys.append(str(content["Key"]))
                if limit is not None and len(keys) >= limit:
                    return keys
        return keys

    def _matches_glob(self, candidate_path: str, pattern: str) -> bool:
        normalized_candidate = candidate_path.lstrip("/")
        normalized_pattern = pattern.lstrip("/")
        if not normalized_pattern:
            return normalized_candidate == ""
        return PurePosixPath(normalized_candidate).match(normalized_pattern)
