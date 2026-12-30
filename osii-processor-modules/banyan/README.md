# Banyan OSII processor module

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 --extra osii python demo.py`.
Turn a sample model reply into a title and box. Add `--live` only to send the
bundled NIST cover image to your configured Nemotron endpoint.

Use **Banyan Nemotron Parse** to distinguish headings, paragraphs and other
elements on a PDF, PNG, JPEG or TIFF. Unlike the local Tesseract reader, this
adapter sends page images to the configured Nemotron endpoint. Use only a
deployment approved to receive them. A running adapter is not proof of model
access. The standalone format list below is broader than the OSII adapter.

**Try it:** select the NIST sample PDF and this extractor. Compare a heading
and a body paragraph with the original. Expect page-linked text segments and
a JSON artifact with normalized element boxes, not one box per word. Inspect
reading order and numbers before reusing the text. For a local alternative,
see the [Tesseract guide](../../osii-core/services/local-tesseract/README.md).

This directory contains the Banyan implementation, Processor API adapter,
configuration template, tests, and isolated host setup. Its processor ID remains
`banyan.nemotron-parse`. The original Banyan documentation follows below.

`make dev` prepares this module with its `osii` extra and starts it on port 8101.
Set `OSII_ENABLE_BANYAN=false` in the repository `.env` to omit it. Configure
Nemotron with this directory's `.env.example` copied to `.env`.
For independent startup, from this directory:

```sh
uv run --extra osii python -m uvicorn banyan_extract.integrations.osii_extractor:app --host 127.0.0.1 --port 8101
```

The former `banyan-ingest` source directory and `banyan-nemotron-parse` host
project are consolidated here. Existing processor IDs and API behavior remain
compatible. See [the OSII integration docs](docs/osii-compatibility.md).

---

# Banyan Extract

`banyan_extract` is a python module that prepares documents for use in GenAI and LLM applications. 

Rather than re-invent the wheel, `banyan_extract` aims to utilize state-of-the-art tools to provide this capability. 


## Installation

### From PyPI (recommended)

In a Python environment (`conda`, `venv`, etc.), use the following:

```bash
cd PATH_TO_REPO/
pip install banyan-extract
```

### From source
```bash
git clone https://github.com/sandialabs/banyan.git
cd banyan/
pip install .
```

### Additional Dependecies

#### Rottaion Detection
For the **rotation detection** functionality, you need Tesseract OCR (version 4.0 or higher recommended) installed on your system

```bash
pip install pytesseract
```

Then install the Tesseract OCR binary:
- **Linux** (Ubuntu/Debian): `sudo apt install tesseract-ocr`
- **Linux** (Fedora/RHEL): `sudo dnf install tesseract`
- **macOS**: `brew install tesseract`
- **Windows**: Download from [Tesseract GitHub](https://github.com/tesseract-ocr/tesseract)

**Note**: Tesseract OCR is only required for automatic rotation detection. Manual rotation works without Tesseract.

**Verify Installation**: After installing, verify Tesseract is working:

```python
import pytesseract
print(pytesseract.get_tesseract_version())
```

### OCR Backend Dependencies

The default OCR backend for PPTX processing is now **Nemotron** (changed from Surya).

To use Nemotron OCR (default):
```bash
pip install .[nemotronparse]
```

To use Surya OCR:
```bash
pip install .[marker]
```

## Supported Tools and File Formats
Currently we provide support for `marker` ([link here](https://github.com/datalab-to/marker)) and NVIDIA's `nemotron-parse` models ([link here](https://build.nvidia.com/nvidia/nemotron-parse)).

To install the necessary dependencies for these tools please use `pip install .[marker]` or `pip install .[nemotronparse]` respectively.

**Default OCR Backend**: Nemotron is now the default OCR backend for PPTX processing (changed from Surya).

Note: please ensure you follow the guidelines and usage licenses of the tools.

### Using Nemotron-parse
Copy `.env.example` to `.env`, then set `NEMOPARSE_ENDPOINT` and, if needed,
`NEMOPARSE_MODEL` for the Nemotron-parse deployment you want to use. Environment
variables with the same names take precedence over the file.

For NVIDIA API Catalog, set `NEMOPARSE_ENDPOINT` to
`https://integrate.api.nvidia.com/v1` and put the API key only in
`NEMOPARSE_API_KEY`. The package also includes an optional OSII processor API
adapter; see [OSII compatibility](docs/osii-compatibility.md).

## Features

### Tesseract OSD Rotation Detection
- **Automatic rotation detection** using Tesseract OCR's Orientation and Script Detection (OSD)
- **Configurable confidence threshold** for reliable results (default: 0.7)
- **Graceful fallback** to 0° rotation when Tesseract is not available
- **Support for standard angles**: 0°, 90°, 180°, and 270° detection
- **Comprehensive error handling** with detailed logging

**Requirements**: Tesseract OCR (version 4.0+) and `pytesseract` package for automatic detection.

### Examples
The `example_*.py` scripts contain basic scripts for processing PDF documents using different OCR tools under the hood.

## CLI Usage
Use `banyan-extract` to run the tool from the command line. Example command that reads in a PDF named `example.pdf` and puts all the extracted content in a directory named `banyan_output`:

```bash
banyan-extract --backend nemoparse example.pdf banyan_output/
```

### Directory Processing (Recursive)
Process all supported files in a directory and its subdirectories:
```bash
banyan-extract input_dir/ output_dir/ --is_input_dir
```

### Custom File Extensions
Filter files by specific extensions:
```bash
banyan-extract input_dir/ output_dir/ --is_input_dir --file_extensions "pdf,pptx"
```

### PPTX Processing with Default Nemotron OCR

```bash
# Process PPTX with default Nemotron OCR backend
banyan-extract presentation.pptx output_dir/

# Process PPTX with Surya OCR backend (explicit)
banyan-extract presentation.pptx output_dir/ --pptx_ocr_backend surya
```

### Saving output

Use `--save_images`, `--save_bbox_data`, and `--save_tables`  if you would like to save all detected images, bbox data (includes text), and tables as csv. 

By default `banyan-extract` cli will save the reconstructed markdown

## Standalone usage
We are defining standalone usage as using Banyan Extract directly and not as a service/part of a larger framework or workflow.

It is recommended you use the cli or `BanyanExtract` wrapper class for standalone usage.

## Usage as a server
We recommend you work with processors directly so you can do custom preprocessing as well as data post-processing
