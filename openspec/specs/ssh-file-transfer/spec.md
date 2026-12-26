# ssh-file-transfer Specification

## Purpose

Transfer files between local and remote servers via SFTP, supporting upload, download, directory listing, and single/batch/recursive deletion.

## Requirements

### Requirement: File Upload

The system SHALL support uploading files from the local machine to a remote SSH server.

#### Scenario: Upload a file

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with direction="upload", local_path, and remote_path
- THEN the system SHALL transfer the file from local_path to remote_path via SFTP
- AND return a success or failure message

### Requirement: File Download

The system SHALL support downloading files from a remote SSH server to the local machine.

#### Scenario: Download a file

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with direction="download", local_path, and remote_path
- THEN the system SHALL transfer the file from remote_path to local_path via SFTP
- AND return a success or failure message

### Requirement: Directory Listing

The system SHALL support listing files and directories on a remote server.

#### Scenario: List directory contents

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with direction="list" and remote_path
- THEN the system SHALL list the contents of the remote directory
- AND return a list of files and subdirectories

### Requirement: Batch and Recursive Deletion

The system SHALL support deleting multiple remote paths and removing non-empty directories within a single MCP tool call.

#### Scenario: Batch delete files

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with direction="delete" and remote_paths containing multiple paths
- THEN the system SHALL delete every path in one tool call
- AND report per-path success or failure

#### Scenario: Recursive directory removal

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with direction="delete", a directory remote_path, and recursive=true
- THEN the system SHALL remove the directory contents and the directory itself
- AND SHALL NOT follow symbolic links found inside the directory

#### Scenario: Directory without recursive flag

- GIVEN an active SSH session exists
- WHEN direction="delete" targets a directory without recursive=true
- THEN the system SHALL leave the directory untouched and report a failure for that path

#### Scenario: Sensitive path rejected

- GIVEN a delete request containing a sensitive path such as /etc or .ssh
- WHEN the paths are validated
- THEN the system SHALL block the whole request without deleting anything

### Requirement: Transfer Error Handling

The system SHALL handle file transfer errors gracefully.

#### Scenario: File not found on remote server

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with a remote_path that does not exist
- THEN the system SHALL return an error message indicating the file was not found

#### Scenario: Permission denied

- GIVEN an active SSH session exists
- WHEN ssh_file_transfer is called with a path the user does not have access to
- THEN the system SHALL return a permission denied error
