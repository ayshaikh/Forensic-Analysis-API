
# USAGE: python parser.py <path_to_ufdr_file> <case_name> [--skip-attachments]


import argparse
import json
import sys
import os
import zipfile
import sqlite3
import re
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Any, Set
from xml.etree import ElementTree as ET
from xml.dom import minidom

# New dependencies for this step
try:
    import networkx as nx
    from sentence_transformers import SentenceTransformer
    import faiss
    import numpy as np
except ImportError:
    print("Required AI/ML libraries not found. Please install them using:", file=sys.stderr)
    print("pip install sentence-transformers faiss-cpu networkx", file=sys.stderr)
    sys.exit(1)

class DatabaseHandler:
    """Handles all SQLite database interactions for a specific case."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.conn = None
        try:
            self.conn = sqlite3.connect(self.db_path)
            print(f"Successfully connected to database: {self.db_path}")
        except sqlite3.Error as e:
            print(f"Error connecting to database: {e}", file=sys.stderr)
            sys.exit(1)

    def create_tables(self):
        """Creates the necessary tables if they don't exist."""
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Creating database tables...")
        cursor.execute('CREATE TABLE IF NOT EXISTS artifacts (id TEXT PRIMARY KEY, data TEXT)')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS attachments (
                id TEXT PRIMARY KEY, case_id TEXT, file_path_on_disk TEXT,
                original_path_on_device TEXT, file_type TEXT, md5_hash TEXT, size_bytes INTEGER
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS timeline_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL,
                timestamp TEXT NOT NULL, event_type TEXT NOT NULL, summary TEXT
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS entities (
                entity_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_name TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                value TEXT NOT NULL,
                UNIQUE(case_name, entity_type, value)
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS anomalies (
                anomaly_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_name TEXT NOT NULL,
                anomaly_type TEXT NOT NULL,
                start_time TEXT,
                end_time TEXT,
                description TEXT
            )
        ''')
        cursor.execute('CREATE TABLE IF NOT EXISTS link_graph (case_name TEXT PRIMARY KEY, graph_data TEXT)')
        self.conn.commit()
        print("Tables created successfully.")

    def insert_artifacts(self, artifacts: Dict, case_id: str):
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Inserting artifacts into database...")
        cursor.execute("INSERT OR REPLACE INTO artifacts (id, data) VALUES (?, ?)",
                       (case_id, json.dumps(artifacts)))
        for media_type in ['images', 'audio', 'videos', 'other_files']:
            for file_meta in artifacts.get(media_type, []):
                try:
                    metadata_items = file_meta.get('metadata', [{}])[0].get('item', [])
                    local_path_item = next((item for item in metadata_items if isinstance(item, dict) and item.get('name') == 'Local Path'), None)
                    local_path = local_path_item.get('_text') if local_path_item else None
                    if not local_path: continue
                    attachment_id = file_meta.get('id', local_path)
                    original_path = file_meta.get('path', '')
                    md5_item = next((item for item in metadata_items if isinstance(item, dict) and item.get('name') == 'MD5'), None)
                    md5 = md5_item.get('_text') if md5_item else None
                    size = file_meta.get('size', 0)
                    cursor.execute("""
                        INSERT OR REPLACE INTO attachments 
                        (id, case_id, file_path_on_disk, original_path_on_device, file_type, md5_hash, size_bytes)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (attachment_id, case_id, local_path, original_path, media_type, md5, size))
                except (KeyError, IndexError, TypeError):
                    continue
        self.conn.commit()
        print("Artifact insertion complete.")

    def insert_timeline_events(self, events: List[Dict], case_id: str):
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Inserting timeline events into database...")
        event_data = [(case_id, event['timestamp'], event['type'], event['summary']) for event in events]
        cursor.executemany("INSERT INTO timeline_events (case_id, timestamp, event_type, summary) VALUES (?, ?, ?, ?)", event_data)
        self.conn.commit()
        print(f"{len(event_data)} timeline events inserted.")

    def insert_entities(self, entities: Dict[str, Set[str]], case_name: str):
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Inserting extracted entities into database...")
        entity_data = []
        count = 0
        for entity_type, value_set in entities.items():
            for value in value_set:
                entity_data.append((case_name, entity_type, value))
                count += 1
        cursor.executemany("INSERT OR IGNORE INTO entities (case_name, entity_type, value) VALUES (?, ?, ?)", entity_data)
        self.conn.commit()
        print(f"{count} unique entities inserted.")

    def insert_anomalies(self, anomalies: List[Dict], case_name: str):
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Inserting detected anomalies into database...")
        anomaly_data = [
            (case_name, anom['type'], anom.get('start'), anom.get('end'), anom['description'])
            for anom in anomalies
        ]
        cursor.executemany("INSERT INTO anomalies (case_name, anomaly_type, start_time, end_time, description) VALUES (?, ?, ?, ?, ?)", anomaly_data)
        self.conn.commit()
        print(f"{len(anomaly_data)} anomalies inserted.")

    def insert_link_graph(self, graph_data: Dict, case_name: str):
        """Inserts the generated link analysis graph data into the database."""
        if not self.conn: return
        cursor = self.conn.cursor()
        print("Inserting link analysis graph into database...")
        cursor.execute("INSERT OR REPLACE INTO link_graph (case_name, graph_data) VALUES (?, ?)",
                       (case_name, json.dumps(graph_data)))
        self.conn.commit()
        print("Link analysis graph inserted.")

    def get_timeline_events(self) -> List[Dict]:
        if not self.conn: return []
        self.conn.row_factory = sqlite3.Row
        cursor = self.conn.cursor()
        cursor.execute("SELECT timestamp, event_type, summary FROM timeline_events ORDER BY timestamp ASC")
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    
    def close(self):
        if self.conn:
            self.conn.close()


def generate_timeline_from_artifacts(artifacts: Dict) -> List[Dict]:
    events = []
    for chat in artifacts.get('chats', []):
        try:
            messages_group = next(mf for mf in chat.get('multiModelField', []) if mf.get('name') == 'Messages')
            for message in messages_group.get('model', []):
                timestamp = next((f.get('value', [{}])[0].get('_text') for f in message.get('field', []) if f.get('name') == 'TimeStamp'), None)
                body = next((f.get('value', [{}])[0].get('_text', 'N/A') for f in message.get('field', []) if f.get('name') == 'Body'), "No Body")
                sender_info = next((f for f in message.get('modelField', []) if f.get('name') == 'From'), {})
                sender_name = next((f.get('value', [{}])[0].get('_text', 'Unknown') for f in sender_info.get('model', [{}])[0].get('field', []) if f.get('name') == 'Name'), "Unknown")
                if timestamp:
                    events.append({'timestamp': timestamp, 'type': 'Message', 'summary': f"From {sender_name}: {body}"})
        except (StopIteration, KeyError, IndexError, TypeError):
            continue
    for contact in artifacts.get('contacts', []):
        try:
            timestamp = next((f.get('value', [{}])[0].get('_text') for f in contact.get('field', []) if f.get('name') == 'TimeCreated'), None)
            name = next((f.get('value', [{}])[0].get('_text') for f in contact.get('field', []) if f.get('name') == 'Name'), "Unknown Name")
            if timestamp:
                events.append({'timestamp': timestamp, 'type': 'Contact Created', 'summary': f"Contact '{name}' was created."})
        except (StopIteration, KeyError, IndexError, TypeError):
            continue
    for media_type in ['images', 'audio', 'videos', 'other_files']:
        for file_meta in artifacts.get(media_type, []):
            try:
                timestamp_info = file_meta.get('accessInfo', [{}])[0].get('timestamp', [])
                timestamp = next((ts.get('_text') for ts in timestamp_info if ts.get('name') == 'CreationTime'), None)
                path = file_meta.get('path', 'Unknown Path')
                if timestamp:
                    events.append({'timestamp': timestamp, 'type': f'{media_type.capitalize().rstrip("s")} Created', 'summary': f"File created at path: {path}"})
            except (StopIteration, KeyError, IndexError, TypeError):
                continue
    return sorted(events, key=lambda x: x['timestamp'])


def extract_entities(artifacts: Dict) -> Dict[str, Set[str]]:
    email_regex = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
    phone_regex = r'\+?[\d\s\-()]{10,}\d'
    entities = {'email': set(), 'phone_number': set()}
    json_string = json.dumps(artifacts)
    entities['email'].update(re.findall(email_regex, json_string))
    potential_phones = re.findall(phone_regex, json_string)
    for phone in potential_phones:
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', phone.strip()):
            entities['phone_number'].add(phone)
    return entities


def detect_anomalies(timeline_events: List[Dict]) -> List[Dict]:
    if not timeline_events: return []
    anomalies = []
    gap_threshold = timedelta(hours=12)
    timestamps = [datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')) for event in timeline_events if 'T' in event['timestamp']]
    if len(timestamps) > 1:
        for i in range(1, len(timestamps)):
            gap = timestamps[i] - timestamps[i-1]
            if gap > gap_threshold:
                anomalies.append({'type': 'Communication Gap', 'start': timestamps[i-1].isoformat(), 'end': timestamps[i].isoformat(), 'description': f"No activity detected for {gap.total_seconds() / 3600:.2f} hours."})
    hourly_activity = {}
    for event in timeline_events:
        try:
            hour_key = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')).strftime('%Y-%m-%d %H:00:00')
            hourly_activity[hour_key] = hourly_activity.get(hour_key, 0) + 1
        except ValueError: continue
    if len(hourly_activity) > 1:
        event_counts = list(hourly_activity.values())
        try:
            mean_activity = statistics.mean(event_counts)
            stdev_activity = statistics.stdev(event_counts) if len(event_counts) > 1 else 0
            spike_threshold = mean_activity + (2 * stdev_activity)
            for hour, count in hourly_activity.items():
                if count > spike_threshold and count > 5:
                    anomalies.append({'type': 'Activity Spike', 'start': hour, 'end': None, 'description': f"Unusually high activity: {count} events in one hour (average is {mean_activity:.2f})."})
        except statistics.StatisticsError: pass
    return anomalies

def generate_link_graph(artifacts: Dict) -> Dict:
    """Generates a node-link graph from communication artifacts."""
    G = nx.Graph()
    
    for chat in artifacts.get('chats', []):
        try:
            participants_group = next((mf for mf in chat.get('multiModelField', []) if mf.get('name') == 'Participants'), None)
            if not participants_group: continue
            
            participants = []
            for party in participants_group.get('model', []):
                identifier = next((f.get('value', [{}])[0].get('_text') for f in party.get('field', []) if f.get('name') == 'Identifier'), None)
                if identifier:
                    participants.append(identifier)
                    G.add_node(identifier, type='Participant')

            messages_group = next(mf for mf in chat.get('multiModelField', []) if mf.get('name') == 'Messages')
            for message in messages_group.get('model', []):
                sender_info = next((f for f in message.get('modelField', []) if f.get('name') == 'From'), {})
                sender_id = next((f.get('value', [{}])[0].get('_text') for f in sender_info.get('model', [{}])[0].get('field', []) if f.get('name') == 'Identifier'), None)

                if not sender_id: continue
                
                for recipient_id in participants:
                    if sender_id != recipient_id:
                        if G.has_edge(sender_id, recipient_id):
                            G[sender_id][recipient_id]['weight'] += 1
                        else:
                            G.add_edge(sender_id, recipient_id, weight=1)
        except (StopIteration, KeyError, IndexError, TypeError):
            continue
            
    return nx.node_link_data(G)

class SemanticSearch:
    """Handles the creation of a semantic search index for text artifacts."""

    def __init__(self, model_name='all-MiniLM-L6-v2'):
        """Initializes the class by loading the sentence transformer model."""
        print("Loading sentence transformer model for semantic search...")
        self.model = SentenceTransformer(model_name)
        print("Model loaded.")

    def collect_text_data(self, artifacts: Dict) -> List[Dict]:
        """Extracts all message bodies to be indexed for searching."""
        documents = []
        doc_id_counter = 0
        print("Collecting text data for indexing...")
        
        for chat in artifacts.get('chats', []):
            try:
                messages_group = next((mf for mf in chat.get('multiModelField', []) if mf.get('name') == 'Messages'), None)
                if not messages_group: continue

                for message in messages_group.get('model', []):
                    body = next((f.get('value', [{}])[0].get('_text', None) for f in message.get('field', []) if f.get('name') == 'Body'), None)
                    if body:
                        documents.append({
                            'id': doc_id_counter,
                            'text': body,
                            'source_artifact': message
                        })
                        doc_id_counter += 1
            except (StopIteration, KeyError, IndexError, TypeError):
                continue
        print(f"Collected {len(documents)} text documents for semantic search.")
        return documents

    def build_and_save_index(self, documents: List[Dict], output_dir: Path):
        """Builds and saves a FAISS index and a mapping file."""
        if not documents:
            print("No text documents found to create a search index.")
            return

        print("Generating text embeddings (this may take a moment)...")
        texts = [doc['text'] for doc in documents]
        embeddings = self.model.encode(texts, show_progress_bar=True, normalize_embeddings=True)
        embeddings = np.array(embeddings, dtype='float32')

        d = embeddings.shape[1]
        index = faiss.IndexFlatIP(d)
        index.add(embeddings)

        index_path = output_dir / "semantic_index.faiss"
        faiss.write_index(index, str(index_path))
        print(f"  -> Saved FAISS index to {index_path}")

        index_mapping = {i: doc for i, doc in enumerate(documents)}
        mapping_path = output_dir / "index_mapping.json"
        with open(mapping_path, 'w', encoding='utf-8') as f:
            json.dump(index_mapping, f, indent=2)
        print(f"  -> Saved index mapping to {mapping_path}")

class UFDRParser:
    def __init__(self, ufdr_path: str):
        self.ufdr_path = Path(ufdr_path)
        self.xml_root = None
        self.ns_map = {}
        if not self.ufdr_path.exists():
            raise FileNotFoundError(f"UFDR file not found: {ufdr_path}")
    
    def _extract_xml_root(self) -> ET.Element:
        try:
            with zipfile.ZipFile(self.ufdr_path, 'r') as zip_file:
                xml_files = [f for f in zip_file.namelist() if f.endswith('.xml')]
                if not xml_files:
                    raise ValueError("No .xml report file found in UFDR archive")
                xml_file_path = xml_files[0]
                with zip_file.open(xml_file_path) as xml_data:
                    return ET.parse(xml_data).getroot()
        except zipfile.BadZipFile:
            raise ValueError("Invalid UFDR file: not a valid ZIP archive")
        except Exception as e:
            raise ValueError(f"Error extracting XML: {str(e)}")

    def get_raw_xml_string(self) -> str:
        try:
            with zipfile.ZipFile(self.ufdr_path, 'r') as zip_file:
                xml_files = [f for f in zip_file.namelist() if f.endswith('.xml')]
                if not xml_files: return ""
                with zip_file.open(xml_files[0]) as xml_data:
                    xml_string = xml_data.read()
                    dom = minidom.parseString(xml_string)
                    return dom.toprettyxml(indent="  ")
        except Exception:
            return ""
            
    def _detect_and_prepare_namespace(self, root: ET.Element) -> Dict[str, str]:
        namespace = ''
        if '}' in root.tag:
            namespace = root.tag.split('}')[0][1:]
        return {'ns': namespace} if namespace else {}

    def load(self) -> None:
        if self.xml_root is None:
            self.xml_root = self._extract_xml_root()
            self.ns_map = self._detect_and_prepare_namespace(self.xml_root)

    def _element_to_dict(self, element: ET.Element) -> Dict[str, Any]:
        result = {k: v for k, v in element.attrib.items()}
        for child in element:
            tag = child.tag.split('}')[-1] if '}' in child.tag else child.tag
            child_content = self._element_to_dict(child)
            if child.text and child.text.strip():
                if not child_content: child_content = child.text.strip()
                else: child_content['_text'] = child.text.strip()
            if tag not in result: result[tag] = []
            result[tag].append(child_content)
        return result

    def extract_artifacts(self) -> Dict[str, List[Dict]]:
        self.load()
        artifacts: Dict[str, List[Dict]] = {'calls': [], 'contacts': [], 'chats': [], 'images': [], 'audio': [], 'videos': [], 'other_files': []}
        decoded_data_path = ".//ns:decodedData" if self.ns_map else ".//decodedData"
        decoded_data_element = self.xml_root.find(decoded_data_path, self.ns_map)
        if decoded_data_element is not None:
            model_type_path = ".//ns:modelType" if self.ns_map else ".//modelType"
            for model_type in decoded_data_element.findall(model_type_path, self.ns_map):
                type_attr = model_type.get('type', '').lower()
                model_path = ".//ns:model" if self.ns_map else ".//model"
                models = model_type.findall(model_path, self.ns_map)
                if type_attr == 'chat':
                    for model in models: artifacts['chats'].append(self._element_to_dict(model))
                elif type_attr == 'contact':
                    for model in models: artifacts['contacts'].append(self._element_to_dict(model))
                elif type_attr == 'call':
                     for model in models: artifacts['calls'].append(self._element_to_dict(model))
        
        tagged_files_path = ".//ns:taggedFiles" if self.ns_map else ".//taggedFiles"
        tagged_files_element = self.xml_root.find(tagged_files_path, self.ns_map)
        if tagged_files_element is not None:
            file_path_search = ".//ns:file" if self.ns_map else ".//file"
            for file_element in tagged_files_element.findall(file_path_search, self.ns_map):
                file_dict = self._element_to_dict(file_element)
                original_path = file_element.get('path', '').lower()
                if any(ext in original_path for ext in ['.jpg', '.jpeg', '.png', '.gif']):
                    artifacts['images'].append(file_dict)
                elif any(ext in original_path for ext in ['.mp3', '.wav', '.ogg', '.m4a']):
                    artifacts['audio'].append(file_dict)
                elif any(ext in original_path for ext in ['.mp4', '.mov', '.avi']):
                    artifacts['videos'].append(file_dict)
                else:
                    artifacts['other_files'].append(file_dict)
        return artifacts

    def extract_physical_attachments(self, output_dir: str):
        self.load()
        artifacts = self.extract_artifacts()
        all_files_metadata = (artifacts.get('images', []) + artifacts.get('audio', []) + artifacts.get('videos', []) + artifacts.get('other_files', []))
        if not all_files_metadata:
            print("No attachment metadata found to extract.")
            return
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        print(f"Extracting physical attachments to '{output_dir}/'...")
        with zipfile.ZipFile(self.ufdr_path, 'r') as zip_file:
            zip_contents = zip_file.namelist()
            for file_info in all_files_metadata:
                try:
                    metadata_items = file_info.get('metadata', [{}])[0].get('item', [])
                    local_path_item = next((item for item in metadata_items if isinstance(item, dict) and item.get('name') == 'Local Path'), None)
                    local_path = local_path_item.get('_text') if local_path_item else None
                    if not local_path: continue
                    zip_path = local_path.replace('\\', '/')
                    if zip_path in zip_contents:
                        out_path = Path(output_dir) / Path(local_path).name
                        with zip_file.open(zip_path) as src, open(out_path, 'wb') as dst:
                            dst.write(src.read())
                except (KeyError, IndexError, TypeError):
                    continue


def main():
    parser = argparse.ArgumentParser(
        description="A command-line tool to process UFDR forensic reports.",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('ufdr_file', help='Path to the .ufdr file to process.')
    parser.add_argument('case_name', help='A unique name for the case (e.g., case-001).')
    parser.add_argument('--skip-attachments', action='store_true', help='Skip extracting physical attachment files.')
    args = parser.parse_args()
    
    try:
        case_name = args.case_name
        print(f"--- Starting Full Process for Case: {case_name} ---")
        
        output_base_dir = Path("output") / case_name
        attachments_dir = output_base_dir / "attachments"
        db_path = output_base_dir / f"{case_name}.db"
        output_base_dir.mkdir(parents=True, exist_ok=True)
        
        db_handler = DatabaseHandler(db_path)
        db_handler.create_tables()
        ufdr_parser = UFDRParser(args.ufdr_file)

        total_steps = 9 if not args.skip_attachments else 8
        current_step = 1

        print(f"\n[{current_step}/{total_steps}] Parsing artifacts...")
        current_step += 1
        artifacts = ufdr_parser.extract_artifacts()
        
        json_out_path = output_base_dir / "artifacts.json"
        with open(json_out_path, 'w', encoding='utf-8') as f:
            json.dump(artifacts, f, indent=2, ensure_ascii=False)

        if not args.skip_attachments:
            print(f"\n[{current_step}/{total_steps}] Extracting physical media attachments...")
            ufdr_parser.extract_physical_attachments(str(attachments_dir))
        current_step += 1

        print(f"\n[{current_step}/{total_steps}] Structuring data and saving artifacts to database...")
        current_step += 1
        db_handler.insert_artifacts(artifacts, case_name)
        
        print(f"\n[{current_step}/{total_steps}] Generating and storing timeline...")
        current_step += 1
        timeline_events = generate_timeline_from_artifacts(artifacts)
        db_handler.insert_timeline_events(timeline_events, case_name)
        
        print(f"\n[{current_step}/{total_steps}] Extracting and storing basic entities...")
        current_step += 1
        entities = extract_entities(artifacts)
        db_handler.insert_entities(entities, case_name)

        print(f"\n[{current_step}/{total_steps}] Detecting anomalies from timeline...")
        current_step += 1
        timeline_for_analysis = db_handler.get_timeline_events()
        anomalies = detect_anomalies(timeline_for_analysis)
        db_handler.insert_anomalies(anomalies, case_name)
        
        print(f"\n[{current_step}/{total_steps}] Generating link analysis graph...")
        current_step += 1
        link_graph_data = generate_link_graph(artifacts)
        db_handler.insert_link_graph(link_graph_data, case_name)

        link_json_path = output_base_dir / "link_analysis.json"
        with open(link_json_path, 'w', encoding='utf-8') as f:
            json.dump(link_graph_data, f, indent=2, ensure_ascii=False)
        print(f"  -> Saved link analysis graph to {link_json_path}")
        
        print(f"\n[{current_step}/{total_steps}] Generating Semantic Search Index...")
        semantic_searcher = SemanticSearch()
        documents = semantic_searcher.collect_text_data(artifacts)
        semantic_searcher.build_and_save_index(documents, output_base_dir)

        db_handler.close()

        print(f"\n--- Process for '{case_name}' Complete! ---")
        print(f"All case files are located in: '{output_base_dir}/'")

    except Exception as e:
        print(f"An error occurred: {str(e)}", file=sys.stderr)
        sys.exit(1)

if __name__ == '__main__':
    main()