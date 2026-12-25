import PictureFile, { canvasFile } from '../picture-file.js';

// The logo of an academic unit in its form (the logo fieldset of academic_unit.html): shows the
// chosen picture in the place of the current logo, whole, reduced to the pixels that the server
// keeps (data-side, LOGO_SIDE of src/units/unit_logo.py), and sends it in PNG, which keeps its
// transparency. So a large picture, which the server refuses, needs no other program. The address
// of an image takes the place of the current logo too, and a picture and an address are never
// sent together
export default class LogoField {
  // The fieldset, HTMLElement, its field of the file and of the address, HTMLInputElement, the
  // latter null when the server allows no address, and the box that removes the logo sent before,
  // null without one
  fieldset;

  input;

  url;

  remove;

  // The logo that the unit has, HTMLImageElement, or null, and the canvas of the chosen picture,
  // HTMLCanvasElement
  current;

  canvas;

  constructor(fieldset) {
    this.fieldset = fieldset;
    this.input = fieldset.querySelector('input[type="file"]');
    this.url = fieldset.querySelector('input[type="url"]');
    this.remove = fieldset.querySelector('.remove input');
    this.current = fieldset.querySelector('.preview img');
    this.canvas = fieldset.querySelector('.preview canvas');
  }

  // Shows the picture or the address that the user chooses, and sends the reduced picture
  start() {
    new PictureFile(this.input).start((picture) => this.show(picture));
    this.url?.addEventListener('change', () => this.showAddress());
    this.input.form.addEventListener('formdata', ({ formData }) => {
      if (!this.canvas.hidden) {
        formData.set(this.input.name, canvasFile(this.canvas, 'image/png'), 'logo.png');
      }
    });
  }

  // Shows the picture, ImageBitmap, in the canvas, or the current logo again without one (null)
  show(picture) {
    this.canvas.hidden = !picture;
    if (this.current) {
      this.current.hidden = Boolean(picture);
    }
    if (picture) {
      const side = Number(this.fieldset.dataset.side);
      const scale = Math.min(1, side / Math.max(picture.width, picture.height));
      this.canvas.width = Math.max(1, Math.round(picture.width * scale));
      this.canvas.height = Math.max(1, Math.round(picture.height * scale));
      const context = this.canvas.getContext('2d');
      context.imageSmoothingQuality = 'high';
      context.drawImage(picture, 0, 0, this.canvas.width, this.canvas.height);
      picture.close();
      // The picture takes the place of the logo that the unit has, whatever it is
      if (this.url) {
        this.url.value = '';
      }
      if (this.remove) {
        this.remove.checked = false;
      }
    }
  }

  // Shows the image of the address that the user wrote, which drops the chosen picture. An image
  // that does not load, e.g. of a server that is not allowed, is not shown
  showAddress() {
    if (!this.url.value) {
      return;
    }
    this.input.value = '';
    this.canvas.hidden = true;
    if (!this.current) {
      this.current = new Image();
      this.current.className = 'unit_logo';
      this.current.alt = '';
      this.canvas.before(this.current);
    }
    this.current.hidden = true;
    this.current.onload = () => {
      this.current.hidden = !this.canvas.hidden;
    };
    this.current.src = this.url.value;
  }
}
