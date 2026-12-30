"""The local PDF reader uses the same MuPDF pixels for the model and saved crops."""

import base64

import pymupdf

from osii.extraction.banyan_extractor import PdfDefaultExtractor


def test_page_and_clipped_picture_keep_pixels_and_provenance():
    reader = PdfDefaultExtractor()
    with pymupdf.open() as doc:
        page = doc.new_page(width=200, height=100)
        page.draw_rect((100, 50, 200, 100), color=None, fill=(1, 0, 0))
        image = reader._render_page_image(page)
    url = reader._image_to_data_url(image)
    assert url.startswith("data:image/png;base64,")
    sent = pymupdf.Pixmap(base64.b64decode(url.split(",")[1], validate=True))
    assert (sent.width, sent.height) == (200, 100)
    assert sent.pixel(10, 20) == (255, 255, 255)
    assert sent.pixel(110, 60) == (255, 0, 0)

    bbox = {"xmin": 0.5, "ymin": 0.5, "xmax": 1.1, "ymax": 1.1}
    picture, = reader._extract_picture_artifacts(page_num=2, image=image, boxes=[
        {"type": "Picture", "bbox": bbox}, {"type": "Picture", "bbox": {}},
        {"type": "Text", "bbox": bbox},
    ])
    crop = pymupdf.Pixmap(picture.data)
    assert (crop.width, crop.height) == (100, 50)
    assert crop.pixel(10, 10) == sent.pixel(110, 60)
    assert picture.source_origin["bbox"] == bbox
    assert picture.source_origin["page"] == 2
    assert picture.related_ids == ["seg-000002"]
