# Third-party notices

## Project copyright and license

Project source and documentation remain copyrighted by their respective contributors. All rights reserved. No project license is granted by this repository. The third-party components below retain their own license terms.

## PDF extraction — pypdf

The public snapshot uses `pypdf==7.3.1` for text extraction from official PDF orders.
PyMuPDF is removed from source and dependency manifests. pypdf does not perform OCR; scanned
orders with no extractable text require human review and must not be treated as verified.

## Fonts — SIL Open Font License (OFL)

Bundled fonts retain their OFL notices; see:

- `frontend/public/fonts/instrument-serif/LICENSE-OFL.txt`
- `frontend/public/fonts/manrope/LICENSE-OFL.txt`

## Other dependencies

All other Python/JS dependencies are pinned in `backend/requirements.txt`
and `frontend/package-lock.json` respectively, under their own licenses.
Refer to those files for the applicable third-party license terms.
