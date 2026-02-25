import os
import time
from google.oauth2 import service_account
from googleapiclient.discovery import build
from deep_translator import GoogleTranslator

class SheetTranslator:
    def __init__(self, credentials_path='credentials.json'):
        self.scopes = ['https://www.googleapis.com/auth/spreadsheets']
        if not os.path.exists(credentials_path):
            raise FileNotFoundError(f"Credentials file not found at {credentials_path}")
        self.credentials = service_account.Credentials.from_service_account_file(
            credentials_path, scopes=self.scopes)
        self.service = build('sheets', 'v4', credentials=self.credentials)
        self.translator = GoogleTranslator(source='ja', target='en')

    def translate_text(self, text):
        if not text or not isinstance(text, str) or text.strip() == "":
            return text
        try:
            # Check for Japanese characters (Hiragana, Katakana, Kanji)
            if any('\u4e00' <= char <= '\u9fff' or '\u3040' <= char <= '\u309f' or '\u30a0' <= char <= '\u30ff' for char in text):
                return self.translator.translate(text)
            return text
        except Exception as e:
            print(f"Translation error: {e}")
            return text

    def clone_and_translate(self, source_id):
        print(f"Fetching source spreadsheet: {source_id}")
        source_ss = self.service.spreadsheets().get(
            spreadsheetId=source_id, includeGridData=True).execute()
        
        title = source_ss.get('properties', {}).get('title', 'Translated Sheet')
        target_ss_body = {'properties': {'title': f"[EN] {title}"}}
        target_ss = self.service.spreadsheets().create(body=target_ss_body).execute()
        target_id = target_ss['spreadsheetId']
        print(f"Created target spreadsheet: {target_id}")

        requests = []
        
        for sheet in source_ss.get('sheets', []):
            properties = sheet.get('properties', {})
            sheet_id = properties.get('sheetId')
            sheet_name = properties.get('title')
            grid_data = sheet.get('data', [{}])[0]
            row_data = grid_data.get('rowData', [])
            
            # 1. Create matching sheet in target if not the first one
            if sheet_id != 0: # Default sheet has ID 0
                requests.append({
                    'addSheet': {
                        'properties': {
                            'title': sheet_name,
                            'gridProperties': properties.get('gridProperties', {})
                        }
                    }
                })

        if requests:
            self.service.spreadsheets().batchUpdate(
                spreadsheetId=target_id, body={'requests': requests}).execute()
            requests = []

        # Refresh target SS to get new sheet IDs if any
        target_ss = self.service.spreadsheets().get(spreadsheetId=target_id).execute()
        target_sheets = {s['properties']['title']: s['properties']['sheetId'] for s in target_ss['sheets']}

        for sheet in source_ss.get('sheets', []):
            s_props = sheet.get('properties', {})
            s_name = s_props.get('title')
            t_sheet_id = target_sheets[s_name]
            
            print(f"Processing sheet: {s_name}...")
            
            # Copy column widths and row heights
            grid_data = sheet.get('data', [{}])[0]
            col_metadata = grid_data.get('columnMetadata', [])
            row_metadata = grid_data.get('rowMetadata', [])
            
            for i, col in enumerate(col_metadata):
                if 'pixelSize' in col:
                    requests.append({
                        'updateDimensionProperties': {
                            'range': {'sheetId': t_sheet_id, 'dimension': 'COLUMNS', 'startIndex': i, 'endIndex': i+1},
                            'properties': {'pixelSize': col['pixelSize']},
                            'fields': 'pixelSize'
                        }
                    })

            # Copy Merges
            for merge in sheet.get('merges', []):
                new_merge = merge.copy()
                new_merge['sheetId'] = t_sheet_id
                requests.append({'mergeCells': {'range': new_merge, 'mergeType': 'MERGE_ALL'}})

            # Translate and Copy Values + Formatting
            rows = grid_data.get('rowData', [])
            translated_rows = []
            
            for r_idx, row in enumerate(rows):
                new_values = []
                for c_idx, cell in enumerate(row.get('values', [])):
                    new_cell = {}
                    # Preserve Format
                    if 'userEnteredFormat' in cell:
                        new_cell['userEnteredFormat'] = cell['userEnteredFormat']
                    
                    # Translate Value
                    val = cell.get('userEnteredValue', {})
                    if 'stringValue' in val:
                        orig_text = val['stringValue']
                        trans_text = self.translate_text(orig_text)
                        new_cell['userEnteredValue'] = {'stringValue': trans_text}
                    elif val:
                        new_cell['userEnteredValue'] = val
                    
                    new_values.append(new_cell)
                translated_rows.append({'values': new_values})

            requests.append({
                'updateCells': {
                    'rows': translated_rows,
                    'fields': 'userEnteredValue,userEnteredFormat',
                    'range': {
                        'sheetId': t_sheet_id,
                        'startRowIndex': 0,
                        'startColumnIndex': 0
                    }
                }
            })

            # Execute in batches to avoid payload limits
            if len(requests) > 50:
                self.service.spreadsheets().batchUpdate(
                    spreadsheetId=target_id, body={'requests': requests}).execute()
                requests = []
                time.sleep(1) # Rate limiting

        if requests:
            self.service.spreadsheets().batchUpdate(
                spreadsheetId=target_id, body={'requests': requests}).execute()

        print(f"Success! Translated sheet available at: https://docs.google.com/spreadsheets/d/{target_id}")
        return target_id

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python translator.py <spreadsheet_id>")
        sys.exit(1)
    
    source_id = sys.argv[1]
    bot = SheetTranslator()
    bot.clone_and_translate(source_id)