# Security and privacy

**Use Batchlanding as a single-user desk on a trusted local machine.** It processes supplier files without sending them to a service. It is not a shared ingestion endpoint, an encrypted data store or a sandbox for adversarial inputs. People and programs with access to the OS account or workspace can read or alter its contents.

## What is visible

| Surface | Contains | Does not intentionally contain |
|---|---|---|
| Inbox, staging, delivered Parquet | Original input bytes or accepted field values; Parquet also includes source/record provenance. | No redaction guarantee. Treat these as sensitive. |
| Profile, contract and ledger | Source/field names, digests, counts, types, chronology, batch status and, for failures, available location/reason. | Sample cells or full rejected rows. |
| Rejection tickets | Source basename, one-based logical record number, field name and stable reason code. | Raw failed values. |
| HTTP interface | Local operational metadata; explicit verified artifact downloads. | Third-party analytics, external fonts, access logs or a raw-cell browser. |

Use neutral source filenames and headers if those identifiers themselves reveal customer information. Supply genuine headers: a headerless file can expose its first data row as field names during inspection. Counts and hashes can also be identifying. **Download Parquet** intentionally exports accepted source data; the browser’s Downloads folder and backup/sync software may retain copies. Large downloads are better handled directly from the verified delivery directory.

## Operate within the boundary

* Keep the workspace in an OS-protected local folder on a disk you control. Set ACLs/permissions and disk encryption appropriate to your data. Do not put it under a web root, public repository or unapproved sync folder. Temporary file removal is not secure erasure.
* Keep the default loopback binding. The HTTP adapter requires the exact local Host, checks request origins and requires a per-server token for action requests. The UI uses local assets and a restrictive Content Security Policy. These checks reduce accidental access from another webpage; they **do not** authenticate OS users or defend against malicious local processes, browser extensions, proxies or a compromised browser. Do not reverse-proxy, tunnel or port-forward the desk.
* Stage flat, quiescent exports. Inputs and managed workspace paths must be ordinary files/directories where expected; links and reparse points are rejected at those checks. Do not permit concurrent untrusted writers to manipulate the filesystem. The app is not a filesystem confinement mechanism.
* Run without administrator privileges. Allow headroom for temporary source capture, DuckDB staging and output verification. There is no general upload quota, wall-clock budget or hard memory ceiling. Treat unusually large or hostile inputs according to your organization’s controls.
* Back up the **whole** stopped workspace, including its ledger and approvals. Run `batchlanding -w desk verify BATCH_ID` before handing files downstream; after an interruption run `batchlanding -w desk recover`. Recovery checks the prepared receipt hash and outputs before adopting an interrupted publication.
* SHA-256 checks are integrity evidence, **not signatures**. A party able to replace a standalone delivery and its receipt can manufacture matching digests. If independent producer identity, tamper-proof history or chain of custody is required, use external signing and protected storage. Compare release downloads against a manifest obtained from a trusted source.

## Reporting a security problem

Do not include supplier files, rejected values, private workspace paths or credentials in public issues. If the repository’s **Security** tab offers **Report a vulnerability**, use it for a private report. Otherwise open a minimal issue requesting a private reporting channel without publishing sensitive details. Include the Batchlanding/Python/DuckDB versions, OS, affected operation and, when possible, a small synthetic example. Ordinary usability or data-contract questions belong in the public issue tracker with redacted inputs.
