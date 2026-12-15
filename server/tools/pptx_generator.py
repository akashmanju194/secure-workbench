"""PowerPoint summary generator.

Every name and finding comes from the caller. Anything missing is written as
"To be filled", never guessed.
"""

import os
import uuid
from typing import Dict, Any, List, Optional
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor

from server.tools.checks import METHOD_LABEL, text

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "workspace"))
os.makedirs(WORKSPACE_DIR, exist_ok=True)

class PptxPresentationGenerator:
    def __init__(self, workspace_path: str = WORKSPACE_DIR):
        self.workspace_path = workspace_path

    def generate_inspection_deck(
        self,
        *,
        title: str,
        subtitle: str,
        slides_data: List[Dict[str, Any]],
        organisation: Optional[str] = None,
        filename_prefix: str = "summary"
    ) -> Dict[str, Any]:
        for slide_data in slides_data:
            if not isinstance(slide_data.get("bullets"), (list, type(None))):
                raise ValueError("bullets must be a list")

        prs = Presentation()
        prs.slide_width = Inches(13.333) # 16:9 Widescreen
        prs.slide_height = Inches(7.5)
        blank_slide_layout = prs.slide_layouts[6]

        # ----------------------------------------------------------------------
        # SLIDE 1: Title Slide (dark)
        # ----------------------------------------------------------------------
        slide_title = prs.slides.add_slide(blank_slide_layout)
        
        # Background shape
        bg = slide_title.shapes.add_shape(1, 0, 0, Inches(13.333), Inches(7.5)) # 1 is msoShapeRectangle
        bg.fill.solid()
        bg.fill.fore_color.rgb = RGBColor(15, 23, 42) # Slate 900
        bg.line.fill.background()

        # Title Box
        txBox = slide_title.shapes.add_textbox(Inches(1.5), Inches(2.2), Inches(10.3), Inches(3.0))
        tf = txBox.text_frame
        tf.word_wrap = True

        p_pre = tf.paragraphs[0]
        p_pre.text = f"Organisation: {text(organisation)}"
        p_pre.font.size = Pt(11)
        p_pre.font.bold = True
        p_pre.font.color.rgb = RGBColor(56, 189, 248) # Cyan

        p_main = tf.add_paragraph()
        p_main.text = text(title)
        p_main.font.size = Pt(36)
        p_main.font.bold = True
        p_main.font.color.rgb = RGBColor(255, 255, 255)

        p_sub = tf.add_paragraph()
        p_sub.text = text(subtitle)
        p_sub.font.size = Pt(18)
        p_sub.font.color.rgb = RGBColor(148, 163, 184) # Slate 400

        # ----------------------------------------------------------------------
        # CONTENT SLIDES
        # ----------------------------------------------------------------------
        for s_data in slides_data:
            slide = prs.slides.add_slide(blank_slide_layout)
            
            # Slide background
            bg_s = slide.shapes.add_shape(1, 0, 0, Inches(13.333), Inches(7.5))
            bg_s.fill.solid()
            bg_s.fill.fore_color.rgb = RGBColor(248, 250, 252) # Light slate
            bg_s.line.fill.background()

            # Header Banner
            header_bar = slide.shapes.add_shape(1, 0, 0, Inches(13.333), Inches(1.2))
            header_bar.fill.solid()
            header_bar.fill.fore_color.rgb = RGBColor(15, 23, 42)
            header_bar.line.fill.background()

            tb_head = slide.shapes.add_textbox(Inches(0.8), Inches(0.25), Inches(11.5), Inches(0.8))
            tf_head = tb_head.text_frame
            p_h = tf_head.paragraphs[0]
            p_h.text = text(s_data.get("title"))
            p_h.font.size = Pt(20)
            p_h.font.bold = True
            p_h.font.color.rgb = RGBColor(255, 255, 255)

            # Left Card: Findings Bullet points
            card_left = slide.shapes.add_shape(1, Inches(0.8), Inches(1.6), Inches(6.0), Inches(5.2))
            card_left.fill.solid()
            card_left.fill.fore_color.rgb = RGBColor(255, 255, 255)
            card_left.line.color.rgb = RGBColor(226, 232, 240)

            tb_bullets = slide.shapes.add_textbox(Inches(1.0), Inches(1.8), Inches(5.6), Inches(4.8))
            tf_b = tb_bullets.text_frame
            tf_b.word_wrap = True
            
            bullets = s_data.get("bullets") or [None]
            for i, b_text in enumerate(bullets):
                p_b = tf_b.paragraphs[0] if i == 0 else tf_b.add_paragraph()
                p_b.text = f"• {text(b_text)}"
                p_b.font.size = Pt(14)
                p_b.font.color.rgb = RGBColor(30, 41, 59)
                p_b.space_after = Pt(12)

            # Right Card: Recommendation / Metrics
            card_right = slide.shapes.add_shape(1, Inches(7.2), Inches(1.6), Inches(5.3), Inches(5.2))
            card_right.fill.solid()
            card_right.fill.fore_color.rgb = RGBColor(241, 245, 249)
            card_right.line.color.rgb = RGBColor(203, 213, 225)

            tb_rec = slide.shapes.add_textbox(Inches(7.5), Inches(1.8), Inches(4.7), Inches(4.8))
            tf_rec = tb_rec.text_frame
            tf_rec.word_wrap = True

            p_rt = tf_rec.paragraphs[0]
            p_rt.text = "RECOMMENDATION"
            p_rt.font.size = Pt(13)
            p_rt.font.bold = True
            p_rt.font.color.rgb = RGBColor(14, 116, 144)

            p_rc = tf_rec.add_paragraph()
            p_rc.text = text(s_data.get("recommendation"))
            p_rc.font.size = Pt(14)
            p_rc.font.color.rgb = RGBColor(51, 65, 85)
            p_rc.space_before = Pt(14)

            # Method label, on every content slide
            tb_label = slide.shapes.add_textbox(Inches(0.8), Inches(6.9), Inches(11.5), Inches(0.4))
            p_label = tb_label.text_frame.paragraphs[0]
            p_label.text = METHOD_LABEL
            p_label.font.size = Pt(12)
            p_label.font.bold = True
            p_label.font.color.rgb = RGBColor(180, 20, 20)

        # Save Deck
        uid = str(uuid.uuid4())[:6]
        filename = f"{filename_prefix}_{uid}.pptx"
        file_path = os.path.join(self.workspace_path, filename)
        prs.save(file_path)

        return {
            "success": True,
            "filename": filename,
            "file_path": file_path,
            "file_size_bytes": os.path.getsize(file_path),
            "slide_count": len(prs.slides)
        }

# Global singleton generator
pptx_generator = PptxPresentationGenerator()
