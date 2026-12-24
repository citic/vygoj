import _ from '../i18n.js';

// Quality of the JPEG photo that the form sends, from 0 to 1. The server encodes it again
const PHOTO_QUALITY = 0.92;
// Pixels of the canvas that an arrow key moves the photo
const KEY_STEP = 16;
// Directions of the arrow keys, which move the photo as dragging it does
const KEY_MOVES = {
  ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
};

// The photo of the user in their preferences (the photo fieldset of user.html): shows the chosen
// file in a canvas, in the circle of the avatars, where the user moves it (dragging it, or with the
// arrow keys) and zooms it, and sends only that square, reduced to the pixels of the canvas, with
// the form. The photos of phones are larger than the requests that the server accepts, and the
// place where they were taken, which their files have, never leaves the computer
export default class AvatarEditor {
  // The field of the file, HTMLInputElement, and the error of a file that is not a picture,
  // HTMLElement
  input;

  error;

  // The box that removes the current photo, HTMLInputElement, or null if the user has none
  remove;

  // The current avatar, or the icon in its place, HTMLElement, and the canvas that takes their
  // place while a file is chosen, HTMLCanvasElement
  current;

  canvas;

  // The paragraph of the zoom, HTMLElement, and its slider, HTMLInputElement
  zoomField;

  zoom;

  // The chosen photo, ImageBitmap, or null, and its pixel in the center of the canvas, number
  photo = null;

  x = 0;

  y = 0;

  // The last place of the pointer that drags the photo, in pixels of the window, PointerEvent
  dragged = null;

  constructor(fieldset) {
    this.input = fieldset.querySelector('input[type="file"]');
    this.remove = fieldset.querySelector('.remove input');
    this.current = fieldset.querySelector('.preview > .avatar:not(canvas)');
    this.canvas = fieldset.querySelector('canvas');
    this.zoomField = fieldset.querySelector('.zoom');
    this.zoom = this.zoomField.querySelector('input');
    this.error = document.createElement('small');
    this.error.className = 'field_error';
    this.error.role = 'alert';
    this.error.hidden = true;
    this.input.after(this.error);
  }

  // Shows the file that the user chooses, moves and zooms it, and sends it with the form
  start() {
    this.input.addEventListener('change', () => this.open());
    this.zoom.addEventListener('input', () => this.draw());
    this.canvas.addEventListener('pointerdown', (event) => {
      this.canvas.setPointerCapture(event.pointerId);
      this.dragged = event;
    });
    this.canvas.addEventListener('pointermove', (event) => {
      if (this.canvas.hasPointerCapture(event.pointerId)) {
        // The canvas has more pixels than the ones that it takes in the page
        const ratio = this.canvas.width / this.canvas.clientWidth;
        this.move(
          (event.clientX - this.dragged.clientX) * ratio,
          (event.clientY - this.dragged.clientY) * ratio,
        );
        this.dragged = event;
      }
    });
    this.canvas.addEventListener('keydown', (event) => {
      if (Object.hasOwn(KEY_MOVES, event.key)) {
        event.preventDefault();
        this.move(...KEY_MOVES[event.key].map((direction) => direction * KEY_STEP));
      }
    });
    this.input.form.addEventListener('formdata', ({ formData }) => {
      if (this.photo) {
        formData.set(this.input.name, this.square(), 'photo.jpg');
      }
    });
  }

  // Reads the chosen file, if any, and shows its center. The form is not sent meanwhile. A file
  // that the browser cannot read is dropped, with an error
  async open() {
    const [file] = this.input.files;
    let photo = null;
    this.error.hidden = true;
    if (file) {
      this.input.setCustomValidity(_('Reading the photo'));
      // Its orientation comes from its metadata, as browsers show pictures
      photo = await createImageBitmap(file).catch(() => null);
      if (this.input.files[0] !== file) {
        // The user chose another file meanwhile, whose own call goes on
        photo?.close();
        return;
      }
      if (!photo) {
        this.input.value = '';
        this.error.textContent = _('The browser cannot read this file as a picture');
        this.error.hidden = false;
      }
    }
    this.input.setCustomValidity('');
    this.show(photo);
  }

  // Shows the photo in the canvas, or the current avatar again without one (null)
  show(photo) {
    this.photo?.close();
    this.photo = photo;
    this.canvas.hidden = !photo;
    this.zoomField.hidden = !photo;
    this.current.hidden = Boolean(photo);
    if (photo) {
      this.x = photo.width / 2;
      this.y = photo.height / 2;
      this.zoom.value = this.zoom.min;
      // A new photo takes the place of the current one
      if (this.remove) {
        this.remove.checked = false;
      }
      this.draw();
    }
  }

  // Pixels of the side of the square of the photo that the canvas shows: the largest one of the
  // photo, or a part of it when it is zoomed
  get side() {
    return Math.min(this.photo.width, this.photo.height) / Number(this.zoom.value);
  }

  // Moves the photo the given pixels of the canvas
  move(right, down) {
    const ratio = this.side / this.canvas.width;
    this.x -= right * ratio;
    this.y -= down * ratio;
    this.draw();
  }

  // Draws the square of the photo around its center, which stays inside the photo, over white,
  // since the JPEG that the form sends has no transparency
  draw() {
    const { canvas, photo, side } = this;
    const inside = (center, size) => Math.min(Math.max(center, side / 2), size - side / 2);
    this.x = inside(this.x, photo.width);
    this.y = inside(this.y, photo.height);
    const context = canvas.getContext('2d');
    context.imageSmoothingQuality = 'high';
    context.fillStyle = 'white';
    context.fillRect(0, 0, canvas.width, canvas.height);
    const corner = [this.x - side / 2, this.y - side / 2];
    context.drawImage(photo, ...corner, side, side, 0, 0, canvas.width, canvas.height);
  }

  // The square that the canvas shows, as a JPEG file. The data of a form is gathered at once, and
  // toBlob() answers later, so the file is read from the data URL
  square() {
    const [, data] = this.canvas.toDataURL('image/jpeg', PHOTO_QUALITY).split(',');
    const bytes = Uint8Array.from(window.atob(data), (char) => char.charCodeAt(0));
    return new Blob([bytes], { type: 'image/jpeg' });
  }
}
