"use strict";

const config = window.PORTRAIT_SITE || {};
const downloadLink = document.getElementById("download");
const downloadNote = document.getElementById("download-note");

if (config.downloadUrl) {
  downloadLink.href = config.downloadUrl;
  downloadLink.download = "FM-Portrait-Studio-0.7.0.zip";
  downloadLink.textContent = "下载 0.7.0";
  downloadNote.hidden = true;
} else {
  downloadLink.href = "#install-steps";
  downloadLink.textContent = "查看安装说明";
  downloadNote.textContent = "安装包尚未公开。";
  downloadNote.hidden = false;
}

if (config.readmeUrl) {
  const readmeLink = document.getElementById("readme-link");
  readmeLink.href = config.readmeUrl;
  readmeLink.textContent = "项目说明";
}
if (config.sourceUrl) {
  if (config.readmeUrl?.startsWith("https://")) {
    document.querySelector('a[href="../docs/PROVIDERS.md"]').href =
      config.sourceUrl + "/blob/HEAD/docs/PROVIDERS.md";
  }
  document.querySelectorAll("[data-source-link]").forEach(link => {
    link.href = config.sourceUrl;
    link.removeAttribute("aria-disabled");
    link.removeAttribute("title");
  });
}

const lightbox = document.getElementById("lightbox");
const lightboxImg = document.getElementById("lightbox-img");
const lightboxTitle = document.getElementById("lightbox-title");
const lightboxImage = lightbox.querySelector(".lightbox-image");
const lightboxCompare = lightbox.querySelector(".lightbox-compare");
const compareOriginal = document.getElementById("compare-original");
const comparePhoto = document.getElementById("compare-photo");

if (typeof lightbox.showModal === "function") {
  document.querySelectorAll("a[data-lightbox]").forEach(link => {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.shiftKey || event.altKey || event.metaKey) return;
      event.preventDefault();
      const imageText = link.querySelector("img")?.alt || link.getAttribute("aria-label");
      lightboxTitle.textContent = link.dataset.caption || imageText;
      const comparing = Boolean(link.dataset.photo);
      lightboxImage.hidden = comparing;
      lightboxCompare.hidden = !comparing;
      if (comparing) {
        compareOriginal.src = link.href;
        comparePhoto.src = link.dataset.photo;
      } else {
        lightboxImg.alt = imageText;
        lightboxImg.src = link.href;
      }
      lightbox.dataset.focus = comparing ? "compare" : link.dataset.focus || "";
      lightbox.showModal();
    });
  });
  document.getElementById("close-lightbox").addEventListener("click", () => lightbox.close());
  lightbox.addEventListener("click", event => {
    if (event.target === lightbox) lightbox.close();
  });
  lightbox.addEventListener("close", () => {
    [lightboxImg, compareOriginal, comparePhoto].forEach(img => img.removeAttribute("src"));
  });
}

const revealItems = document.querySelectorAll("[data-reveal]");
const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
if (revealItems.length && "IntersectionObserver" in window && !motion.matches) {
  const observer = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("is-visible");
      observer.unobserve(entry.target);
    });
  }, { rootMargin: "0px 0px 64px 0px" });
  revealItems.forEach(item => observer.observe(item));
  document.documentElement.classList.add("reveal-ready");
  function reduceMotion(event) {
    if (!event.matches) return;
    observer.disconnect();
    document.documentElement.classList.remove("reveal-ready");
    revealItems.forEach(item => item.classList.add("is-visible"));
  }
  if (motion.addEventListener) motion.addEventListener("change", reduceMotion);
  else motion.addListener(reduceMotion);
}
