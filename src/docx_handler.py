import docx
from docx.document import Document as _Document
from docx.oxml.text.paragraph import CT_P
from docx.oxml.table import CT_Tbl
from docx.table import _Cell, Table
from docx.text.paragraph import Paragraph

class DocxHandler:
    """
    Handles reading and writing of .docx files for PII redaction.
    Preserves document structure and text formatting across runs.
    """

    def _iter_block_items(self, parent):
        """
        Yield each paragraph and table child within *parent*, in document order.
        Each returned value is an instance of either Table or Paragraph.
        """
        if isinstance(parent, _Document):
            parent_elm = parent.element.body
        elif isinstance(parent, _Cell):
            parent_elm = parent._tc
        else:
            # Fallback for Header / Footer
            parent_elm = parent._element

        for child in parent_elm.iterchildren():
            if isinstance(child, CT_P):
                yield Paragraph(child, parent)
            elif isinstance(child, CT_Tbl):
                yield Table(child, parent)

    def extract_text_with_runs(self, paragraph: Paragraph) -> dict:
        """
        Extracts text from a paragraph and keeps track of the runs for reassembly.
        Returns a dictionary with full text and run mapping.
        """
        full_text = ""
        run_mapping = []
        
        for run in paragraph.runs:
            start_index = len(full_text)
            text = run.text
            full_text += text
            end_index = len(full_text)
            if text:
                run_mapping.append({'run': run, 'start': start_index, 'end': end_index, 'text': text})
                
        return {
            'paragraph': paragraph,
            'full_text': full_text,
            'runs': run_mapping
        }

    def read_docx(self, filepath: str) -> list[dict]:
        """
        Reads a .docx file and extracts all text from paragraphs, tables, and headers/footers.
        Returns a list of structured representations mapping text to source.
        """
        doc = docx.Document(filepath)
        extracted_data = []

        # 1. Main Document Body (Paragraphs and Tables in order)
        for block in self._iter_block_items(doc):
            if isinstance(block, Paragraph):
                data = self.extract_text_with_runs(block)
                if data['full_text'].strip():
                    extracted_data.append(data)
            elif isinstance(block, Table):
                for row in block.rows:
                    for cell in row.cells:
                        for nested_block in self._iter_block_items(cell):
                            if isinstance(nested_block, Paragraph):
                                data = self.extract_text_with_runs(nested_block)
                                if data['full_text'].strip():
                                    extracted_data.append(data)
                                    
        # 2. Headers and Footers
        for section in doc.sections:
            for header_footer in [section.header, section.footer]:
                if header_footer and not header_footer.is_linked_to_previous:
                    for block in self._iter_block_items(header_footer):
                         if isinstance(block, Paragraph):
                             data = self.extract_text_with_runs(block)
                             if data['full_text'].strip():
                                 extracted_data.append(data)
                         elif isinstance(block, Table):
                            for row in block.rows:
                                for cell in row.cells:
                                    for nested_block in self._iter_block_items(cell):
                                        if isinstance(nested_block, Paragraph):
                                            data = self.extract_text_with_runs(nested_block)
                                            if data['full_text'].strip():
                                                extracted_data.append(data)

        return extracted_data

    def _replace_text_in_runs(self, paragraph: Paragraph, replacements: list[tuple[int, int, str]]):
        """
        Replaces text across multiple runs in a paragraph based on replacement spans.
        replacements: list of (start_idx, end_idx, new_text)
        """
        if not replacements:
            return

        # Sort replacements by start index (descending) to avoid index shifting issues
        replacements.sort(key=lambda x: x[0], reverse=True)

        full_text = ""
        runs_map = []
        for run in paragraph.runs:
            start = len(full_text)
            full_text += run.text
            end = len(full_text)
            runs_map.append({'run': run, 'start': start, 'end': end, 'text': run.text})

        for start_idx, end_idx, new_text in replacements:
            runs_involved = [
                r for r in runs_map 
                if (r['start'] < end_idx and r['end'] > start_idx)
            ]
            
            if not runs_involved:
                continue

            first_run = runs_involved[0]
            
            # Case 1: Replacement is entirely within one run
            if len(runs_involved) == 1:
                local_start = start_idx - first_run['start']
                local_end = end_idx - first_run['start']
                run_text = first_run['run'].text
                
                # Replace the segment
                first_run['run'].text = run_text[:local_start] + new_text + run_text[local_end:]
                continue
                
            # Case 2: Replacement spans multiple runs
            local_start = start_idx - first_run['start']
            run_text = first_run['run'].text
            prefix = run_text[:local_start]
            first_run['run'].text = prefix + new_text
            
            for middle_run in runs_involved[1:-1]:
                middle_run['run'].text = ""
                
            last_run = runs_involved[-1]
            local_end = end_idx - last_run['start']
            run_text = last_run['run'].text
            suffix = run_text[local_end:]
            last_run['run'].text = suffix

    def write_redacted_docx(self, filepath: str, original_filepath: str, replacements_map: dict[str, list[tuple[int, int, str]]]):
        """
        Opens original docx, applies replacements, and saves to a new file.
        replacements_map: maps paragraph full text to a list of (start_index, end_index, replacement_text)
        Preserves formatting (bold, italic, font, etc) by applying text changes appropriately to existing runs.
        """
        doc = docx.Document(original_filepath)
        
        def process_blocks(parent):
            for block in self._iter_block_items(parent):
                if isinstance(block, Paragraph):
                    full_text = "".join(r.text for r in block.runs)
                    if full_text in replacements_map:
                        self._replace_text_in_runs(block, replacements_map[full_text])
                elif isinstance(block, Table):
                    for row in block.rows:
                        for cell in row.cells:
                            process_blocks(cell)

        # Process main body
        process_blocks(doc)
        
        # Process headers/footers
        for section in doc.sections:
            for header_footer in [section.header, section.footer]:
                if header_footer and not header_footer.is_linked_to_previous:
                    process_blocks(header_footer)
                    
        doc.save(filepath)
