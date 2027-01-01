const body = document.body;
const slides = document.querySelectorAll('.slide');
const leftBtn = document.getElementById('left');
const rightBtn = document.getElementById('right');
const infoBtn = document.getElementById('info');
const notesDialog = document.getElementById('notes-lightbox');
const notesDialogContent = document.getElementById('notes-lightbox-content');
const notesDialogClose = document.getElementById('notes-lightbox-close');

let activeSlide = 0;
let activeImageSrc = '';

rightBtn.addEventListener('click', () => {
  activeSlide++;

  if (activeSlide > slides.length - 1) {
    activeSlide = 0;
  }

  setActiveSlide();
});

infoBtn.addEventListener('click', () => {
  const activeSlideElement = slides[activeSlide];
  const notes = activeSlideElement
    ? activeSlideElement.querySelector('.slide-notes')
    : null;

  if (!notes || !notes.innerHTML.trim()) {
    return;
  }

  notesDialogContent.innerHTML = notes.innerHTML;
  notesDialog.hidden = false;
  notesDialogClose.focus();
});

notesDialogClose.addEventListener('click', () => {
  notesDialog.hidden = true;
  infoBtn.focus();
});

notesDialog.addEventListener('click', (event) => {
  if (event.target === notesDialog) {
    notesDialog.hidden = true;
    infoBtn.focus();
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !notesDialog.hidden) {
    notesDialog.hidden = true;
    infoBtn.focus();
  }
});

leftBtn.addEventListener('click', () => {
  activeSlide--;

  if (activeSlide < 0) {
    activeSlide = slides.length - 1;
  }

  setActiveSlide();
});

function setActiveSlide() {
  slides.forEach((slide) => {
    slide.classList.remove('active');
    slide.querySelector('.slide-image').classList.remove('active-image');
  });

  const activeSlideElement = slides[activeSlide];
  activeSlideElement.classList.add('active');
  activeSlideElement
    .querySelector('.slide-image')
    .classList.add('active-image');

  updateInfoButton();

  activeImageSrc = activeSlideElement
    .querySelector('.slide-image img')
    .getAttribute('src');
}

function updateInfoButton() {
  const activeSlideElement = slides[activeSlide];
  const notes = activeSlideElement
    ? activeSlideElement.querySelector('.slide-notes')
    : null;
  infoBtn.disabled = !notes || !notes.innerHTML.trim();
}

updateInfoButton();
