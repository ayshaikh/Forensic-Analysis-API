# UFDR Backend - Forensic Analysis System

A FastAPI-based backend service for processing and analyzing Universal Forensic Data Reader (UFDR) files. This system extracts forensic artifacts, creates semantic indexes, generates link analysis, and provides a RESTful API for querying case data.

**Note**: This is the backend API. The frontend application is maintained in a separate repository.

## Features

- **UFDR File Parsing**: Extract and process UFDR forensic data files
- **Artifact Extraction**: Automatically identify and index forensic artifacts
- **Semantic Search**: AI-powered semantic indexing using sentence transformers
- **Link Analysis**: Generate network graphs of relationships between artifacts
- **RESTful API**: FastAPI-based API for data queries and retrieval
- **SQLite Storage**: Efficient local database storage for case data
- **Attachment Handling**: Extract and manage case attachments

## Project Structure

```
.
├── api.py              # FastAPI application and endpoints
├── parser.py           # UFDR file parser and data processor
├── requirements.txt    # Python dependencies
├── README.md           # This file
├── LICENSE             # Project license
└── output/             # Generated case data (git-ignored)
    └── Case_1/
        ├── artifacts.json
        ├── index_mapping.json
        ├── link_analysis.json
        ├── semantic_index.faiss
        └── attachments/
```

## Installation

### Prerequisites

- Python 3.8 or higher
- pip package manager

### Setup

1. Clone the repository:
```bash
git clone https://github.com/yourusername/ufdr-backend.git
cd ufdr-backend
```

2. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### Processing a UFDR File

```bash
python parser.py <path_to_ufdr_file> <case_name> [--skip-attachments]
```

**Arguments:**
- `<path_to_ufdr_file>`: Path to the UFDR file to process
- `<case_name>`: Name for the case (used for output directory)
- `--skip-attachments`: Optional flag to skip attachment extraction

**Example:**
```bash
python parser.py report1.ufdr Case_1
```

This will:
- Extract forensic artifacts from the UFDR file
- Create semantic embeddings using AI models
- Generate link analysis graphs
- Store results in `output/Case_1/` directory

### Running the API Server

```bash
uvicorn api:app --reload
```

The API will be available at `http://localhost:8000`

API documentation (Swagger UI): `http://localhost:8000/docs`

### Available API Endpoints

- `GET /cases` - List all processed cases
- `GET /cases/{case_name}/artifacts` - Get artifacts for a case
- Additional endpoints through Swagger UI documentation

## API Response Examples

### List Cases
```bash
curl http://localhost:8000/cases
```

Response:
```json
{
  "cases": ["Case_1", "Case_2"]
}
```

## Dependencies

- **fastapi**: Modern web framework for building APIs
- **uvicorn**: ASGI web server
- **sentence-transformers**: AI model for semantic search
- **faiss**: Vector similarity search library
- **networkx**: Network/graph analysis
- **numpy**: Numerical computing

See `requirements.txt` for specific versions.

## Development

### Running Tests

```bash
pytest
```

### Code Style

Follow PEP 8 conventions. Use type hints where possible.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Built With

- [FastAPI](https://fastapi.tiangolo.com/) - Modern Python web framework
- [Sentence Transformers](https://sbert.net/) - AI-powered semantic embeddings
- [FAISS](https://github.com/facebookresearch/faiss) - Vector similarity search

## Support

For issues and questions, please open an issue on GitHub.

---

**Note**: UFDR files contain sensitive forensic data. Handle with appropriate security measures and compliance with relevant regulations.
