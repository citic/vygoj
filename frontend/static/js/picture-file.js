import _ from './i18n.js';

// The files of pictures that the user chooses in a form, the photo of an avatar
// (user/avatar-editor.js) and the logo of an academic unit (admin/logo-field.js): they are read
// from the file and drawn in a canvas, which sends only the pixels that the server needs. The
// canvas also avoids blob: URLs, which the policy of the pages forbids in images

// Reads the pictures of a file field, and shows the error of a file that is not one
export default class PictureFile {
  // The field of the file, HTMLInputElement, and the error below it, HTMLElement
  input;

  error;

  constructor(input) {
    this.input = input;
    this.error = document.createElement('small');
    this.error.className = 'field_error';
    this.error.role = 'alert';
    this.error.hidden = true;
    input.after(this.error);
  }

  // Calls show() with the picture of each file that the user chooses, ImageBitmap, or null when
  // there is none. The form is not sent while it is read. A file that the browser cannot read is
  // dropped, with an error
  start(show) {
    this.input.addEventListener('change', async () => {
      const [file] = this.input.files;
      let picture = null;
      this.error.hidden = true;
      if (file) {
        this.input.setCustomValidity(_('Reading the picture'));
        // Its orientation comes from its metadata, as browsers show pictures
        picture = await createImageBitmap(file).catch(() => null);
        if (this.input.files[0] !== file) {
          // The user chose another file meanwhile, whose own event goes on
          picture?.close();
          return;
        }
        if (!picture) {
          this.input.value = '';
          this.error.textContent = _('The browser cannot read this file as a picture');
          this.error.hidden = false;
        }
      }
      this.input.setCustomValidity('');
      show(picture);
    });
  }
}

/**
 * Return the picture that the canvas shows as a file. The data of a form is gathered at once, and
 * toBlob() answers later, so the file is read from the data URL
 * @param {HTMLCanvasElement} canvas
 * @param {string} type - image/jpeg, or image/png, which keeps the transparency
 * @param {number} quality - Only for JPEG, from 0 to 1
 * @returns {Blob}
 */
export function canvasFile(canvas, type, quality = undefined) {
  const [, data] = canvas.toDataURL(type, quality).split(',');
  const bytes = Uint8Array.from(window.atob(data), (char) => char.charCodeAt(0));
  return new Blob([bytes], { type });
}
