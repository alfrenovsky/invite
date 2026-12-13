(function () {
    let slides = [];
    let progressSlots = [];
    const progressContainer = document.getElementById('progressBarsContainer');
    const tapLeft = document.getElementById('tapLeft');
    const tapRight = document.getElementById('tapRight');
    const btnDesktopPrev = document.getElementById('btnDesktopPrev');
    const btnDesktopNext = document.getElementById('btnDesktopNext');
    const isMobileDevice = /Android|iPhone|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
        (window.matchMedia && window.matchMedia('(hover: none) and (pointer: coarse)').matches && window.screen.width <= 768);
    const isDesktop = !isMobileDevice;

    function applyDeviceModeClass() {
        if (document.body) {
            document.body.classList.toggle('is-mobile-mode', isMobileDevice);
            document.body.classList.toggle('is-desktop-mode', isDesktop);
            if (isDesktop) {
                const desktopVid = document.getElementById('desktopBgVideo');
                if (desktopVid) {
                    desktopVid.play().catch(() => {});
                }
            }
        }
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', applyDeviceModeClass);
    } else {
        applyDeviceModeClass();
    }

    const toast = document.getElementById('toast');
    const container = document.getElementById('storyContainer');


    let currentIndex = 0;


    let isAutoplay = true;
    let isPaused = false;
    let slideStartTime = 0;
    let elapsedTimeOnSlide = 0;
    let animationFrameId = null;

    // Screen Wake Lock (prevents mobile screen saver while story plays)
    let wakeLockSentinel = null;
    async function requestWakeLock() {
        if (!('wakeLock' in navigator) || document.visibilityState !== 'visible') return;
        if (wakeLockSentinel && !wakeLockSentinel.released) return;
        try {
            wakeLockSentinel = await navigator.wakeLock.request('screen');
            wakeLockSentinel.addEventListener('release', () => {
                wakeLockSentinel = null;
            });
        } catch (err) {
            // Silently ignore (e.g. battery saver, unsupported context, or gesture required)
        }
    }

    function releaseWakeLock() {
        if (wakeLockSentinel) {
            try {
                wakeLockSentinel.release().catch(() => {});
            } catch (err) {}
            wakeLockSentinel = null;
        }
    }

    // Auto-Save Configuration
    const AUTOSAVE_CONFIG = {
        CLICK_DEBOUNCE_MS: 400,
        INPUT_DEBOUNCE_MS: 1200,
        RETRY_DELAY_MS: 4000
    };

    const dirtyGuests = new Set();
    const savedGuestStates = {};
    let autoSaveTimer = null;
    let isSaving = false;

    // ==============================================================
    // 🔗 URL Hash Navigation (#1, #2, #3... or #rsvp)
    // ==============================================================
    function getTargetIndexFromHash() {
        if (!slides || slides.length === 0) return 0;
        const rawHash = (window.location.hash || '').replace(/^#/, '').trim().toLowerCase();
        if (!rawHash) return 0;

        // Check if matching slide slug/id (#lugar, #portada, #rsvp, #intro, etc.)
        const foundIdx = slides.findIndex(s => {
            const sid = (s.getAttribute('data-slide-id') || '').toLowerCase();
            return sid === rawHash;
        });
        if (foundIdx !== -1) return foundIdx;

        // Fallback: check if numeric 1-indexed (#1, #2, #3...)
        const num = parseInt(rawHash, 10);
        if (!isNaN(num) && num >= 1 && num <= slides.length) {
            return num - 1;
        }

        return 0;
    }

    function updateUrlHash(index) {
        if (!slides || slides.length === 0) return;
        const currentSlide = slides[index];
        const slideId = currentSlide ? currentSlide.getAttribute('data-slide-id') : null;
        const targetHash = '#' + (slideId || (index + 1));
        if (window.location.hash !== targetHash) {
            history.replaceState(null, '', targetHash);
        }
    }

    window.addEventListener('hashchange', () => {
        const targetIdx = getTargetIndexFromHash();
        if (targetIdx !== currentIndex) {
            goToSlide(targetIdx);
        }
    });

    // ==============================================================
    // 📊 Progress Bars UI
    // ==============================================================
    function buildProgressBars() {
        if (!progressContainer) return;
        progressContainer.innerHTML = '';
        slides.forEach((_, idx) => {
            const slot = document.createElement('div');
            slot.className = 'progress-bar-slot';
            slot.innerHTML = '<div class="progress-bar-fill"></div>';
            slot.addEventListener('click', (e) => {
                e.stopPropagation();
                goToSlide(idx);
            });
            progressContainer.appendChild(slot);
        });
        progressSlots = Array.from(progressContainer.children);
        updateProgressDisplay(100);
    }

    function updateProgressDisplay(percent) {
        progressSlots.forEach((slot, idx) => {
            const fill = slot.querySelector('.progress-bar-fill');
            if (!fill) return;
            if (idx < currentIndex) {
                slot.classList.add('completed');
                fill.style.width = '100%';
            } else if (idx === currentIndex) {
                slot.classList.remove('completed');
                fill.style.width = `${Math.min(100, Math.max(0, percent))}%`;
            } else {
                slot.classList.remove('completed');
                fill.style.width = '0%';
            }
        });
    }

    // ==============================================================
    // 📱 Slide Presentation & Animation Engine
    // ==============================================================
    function getVideoType(videoElement) {
        if (!videoElement) return 'none';
        const src = videoElement.currentSrc || videoElement.src || (videoElement.querySelector('source') ? videoElement.querySelector('source').getAttribute('src') : '') || '';
        const filename = src.split('/').pop().split('?')[0].trim();

        // background_video... (case insensitive) -> play indefinitely
        if (/^background_video/i.test(filename) || /^background/i.test(filename)) {
            return 'background';
        }
        // videoSomething (case insensitive) or video slide -> play once, advance to next slide on finish
        if (/^video/i.test(filename) || /^intro/i.test(filename) || (videoElement && videoElement.closest && videoElement.closest('.video-slide'))) {
            return 'single';
        }
        return 'other';
    }

    function showSlide(index) {
        if (slides.length === 0) return;
        if (index < 0) index = 0;
        if (index >= slides.length) index = slides.length - 1;

        const currentSlide = slides[index];
        const currentSlideId = currentSlide ? currentSlide.getAttribute('data-slide-id') : null;

        slides.forEach((s, idx) => {
            const video = s.querySelector('video');
            const audio = s.querySelector('audio');
            const offset = idx - index;
            s.classList.remove('active', 'side-slide', 'hidden-slide', 'prev-slide', 'next-slide');

            if (offset === 0) {
                s.classList.add('active');
                s.style.transform = isDesktop ? 'translateX(0) scale(1)' : 'translateX(0)';
                s.style.opacity = '1';
                s.style.visibility = 'visible';
                s.style.filter = 'blur(0px) brightness(1)';
                s.style.zIndex = '300';
                s.style.cursor = 'default';
                if (video) {
                    const hasLoopAttr = s.hasAttribute('data-video-loop');
                    const isLoop = hasLoopAttr
                        ? (s.getAttribute('data-video-loop') === 'true' || s.dataset.videoLoop === 'true')
                        : (getVideoType(video) === 'background');

                    video.loop = isLoop;
                    if (isLoop) {
                        video.setAttribute('loop', 'loop');
                        video.onended = null;
                    } else {
                        video.removeAttribute('loop');
                        video.onended = () => {
                            video.pause();
                        };
                    }
                    if (!video.dataset.syncBound) {
                        video.dataset.syncBound = 'true';
                        video.addEventListener('waiting', () => { isBuffering = true; });
                        video.addEventListener('stalled', () => { isBuffering = true; });
                        video.addEventListener('playing', () => { isBuffering = false; });
                        video.addEventListener('canplay', () => { isBuffering = false; });
                    }

                    const preloader = document.getElementById('storyPreloader');
                    const isPreloading = preloader && !preloader.classList.contains('hidden') && preloader.style.display !== 'none';
                    if (!isPreloading) {
                        video.currentTime = 0;
                        video.play().catch(() => { });
                    }
                }
                if (audio) {
                    audio.currentTime = 0;
                    audio.play().catch(() => { });
                }
            } else {
                if (video) {
                    video.pause();
                }
                if (audio) {
                    audio.pause();
                }
                if (isDesktop) {

                    const sign = offset > 0 ? 1 : -1;
                    const absOffset = Math.abs(offset);
                    const shiftPx = sign * (390 * 0.76 + (absOffset - 1) * 165);

                    s.style.setProperty('--slide-transform', `translateX(${shiftPx}px) scale(0.40)`);
                    s.style.setProperty('--slide-hover-transform', `translateX(${shiftPx}px) scale(0.43)`);
                    s.style.transform = `translateX(${shiftPx}px) scale(0.40)`;

                    s.style.zIndex = (20 - absOffset).toString();
                    s.style.visibility = 'visible';
                    s.style.cursor = 'pointer';

                    const opacityVal = Math.max(0.35, 0.85 - (absOffset - 1) * 0.15).toString();
                    s.style.opacity = opacityVal;

                    if (offset < 0) {
                        s.classList.add('side-slide', 'prev-slide');
                        s.style.filter = 'blur(0px) brightness(0.95)';
                    } else {
                        s.classList.add('side-slide', 'next-slide');
                        s.style.filter = 'blur(10px) brightness(0.55)';
                    }
                } else {
                    // Mobile Slide Clean State (Only active slide is visible!)
                    s.style.opacity = '0';
                    s.style.visibility = 'hidden';
                    s.style.filter = 'none';
                    if (offset > 0) {
                        s.classList.add('next-slide');
                        s.style.transform = 'translateX(100%)';
                        s.style.zIndex = (200 - offset).toString();
                    } else {
                        s.classList.add('prev-slide');
                        s.style.transform = 'translateX(-100%)';
                        s.style.zIndex = (200 + offset).toString();
                    }
                    s.style.cursor = 'default';
                }
            }
        });

        // Mantener tap-zones activas en todos los slides
        if (tapLeft) tapLeft.style.pointerEvents = 'auto';
        if (tapRight) tapRight.style.pointerEvents = 'auto';
    }

    function updateStoryScale() {
        if (!container) return;
        if (isDesktop) {
            const targetHeight = Math.min(window.innerHeight * 0.98, 1664);
            let scale = targetHeight / 711;
            // On PC when the window is narrow, scale proportionally down to fit horizontally
            const maxAllowedWidth = window.innerWidth * 0.96;
            if ((390 * scale) > maxAllowedWidth) {
                scale = maxAllowedWidth / 390;
            }
            container.style.setProperty('--scale', scale.toFixed(4));
            container.style.setProperty('--base-height', '711px');
            container.style.setProperty('--canvas-scale', '1');
            container.style.setProperty('--elements-scale', '1');
            container.style.transformOrigin = 'center center';
        } else {
            // Mobile: Scale horizontally to 100% screen width, height adapts naturally
            const scale = window.innerWidth / 390;
            const baseHeight = window.innerHeight / scale;
            const canvasScale = Math.min(1, baseHeight / 711);

            container.style.setProperty('--scale', scale.toFixed(4));
            container.style.setProperty('--base-height', `${baseHeight.toFixed(1)}px`);
            container.style.setProperty('--canvas-scale', canvasScale.toFixed(4));
            container.style.setProperty('--elements-scale', canvasScale.toFixed(4));
            container.style.transformOrigin = 'top center';
            const wrapper = container.closest('.stories-wrapper') || document.querySelector('.stories-wrapper');
            if (wrapper) wrapper.style.alignItems = 'flex-start';
        }
    }

    window.addEventListener('resize', () => {
        updateStoryScale();
        showSlide(currentIndex);
    });

    function startSlideTimer() {
        clearTimers();
        if (slides.length === 0) return;
        const slide = slides[currentIndex];
        if (!slide) return;

        const video = slide.querySelector('video');

        let duration = parseInt(slide.getAttribute('data-duration'), 10);
        if (isNaN(duration)) {
            duration = (video && video.duration && !isNaN(video.duration)) ? Math.round(video.duration * 1000) : 7000;
        }

        // Regla: solo debe detenerse el autoplay si el tiempo de la diapositiva es cero (o menor)
        if (duration <= 0) {
            updateProgressDisplay(100);
            return;
        }

        slideStartTime = performance.now() - elapsedTimeOnSlide;

        function tick(now) {
            // Si el video se detiene, no carga o está en buffering, se pausa el tiempo
            const isVideoStalled = video && (
                isBuffering ||
                video.seeking ||
                video.readyState < 2 ||
                (video.paused && !video.ended)
            );

            if (!isPaused && !isBuffering && !isVideoStalled) {
                elapsedTimeOnSlide = now - slideStartTime;
            } else {
                slideStartTime = now - elapsedTimeOnSlide;
            }

            const percent = (elapsedTimeOnSlide / duration) * 100;
            updateProgressDisplay(percent);

            if (elapsedTimeOnSlide >= duration) {
                nextSlide();
            } else {
                animationFrameId = requestAnimationFrame(tick);
            }
        }

        animationFrameId = requestAnimationFrame(tick);
    }

    function clearTimers() {
        if (animationFrameId) {
            cancelAnimationFrame(animationFrameId);
            animationFrameId = null;
        }
    }

    let isNavigating = false;
    let lastNavTime = 0;
    const NAV_DEBOUNCE_MS = 380;

    function flashCeliacBox(card) {
        if (!card) return;
        const celiacCheck = card.querySelector('.rsvp-celiac-checkbox');
        if (celiacCheck && celiacCheck.checked) return; // Salvo que esté elegido

        const celiacLabel = card.querySelector('.rsvp-celiac-label');
        if (!celiacLabel) return;

        if (card._celiacHighlightTimeout) {
            clearTimeout(card._celiacHighlightTimeout);
        }
        celiacLabel.classList.remove('celiac-pulse-highlight');
        void celiacLabel.offsetWidth; // Force reflow
        celiacLabel.classList.add('celiac-pulse-highlight');

        card._celiacHighlightTimeout = setTimeout(() => {
            celiacLabel.classList.remove('celiac-pulse-highlight');
            card._celiacHighlightTimeout = null;
        }, 2000);
    }

    function isGuestHalfReady(card) {
        if (!card) return false;
        const status = card.getAttribute('data-status') || '';
        if (status !== 'si') return false;
        const gid = card.getAttribute('data-guest-id');
        const inpN = card.querySelector(`input[name="nombre_${gid}"]`);
        const inpA = card.querySelector(`input[name="apellido_${gid}"]`);
        const n = inpN ? inpN.value.trim() : '';
        const a = inpA ? inpA.value.trim() : '';
        const selMenu = card.querySelector('.rsvp-menu-btn.selected');
        return (!n || !a || !selMenu);
    }

    function highlightHalfReadyCard(card) {
        if (!card) return;
        const gid = card.getAttribute('data-guest-id');
        const inpN = card.querySelector(`input[name="nombre_${gid}"]`);
        const inpA = card.querySelector(`input[name="apellido_${gid}"]`);
        const n = inpN ? inpN.value.trim() : '';
        const a = inpA ? inpA.value.trim() : '';
        const selMenu = card.querySelector('.rsvp-menu-btn.selected');

        if (!n && inpN) inpN.classList.add('input-pulse-error');
        if (!a && inpA) inpA.classList.add('input-pulse-error');
        if (!selMenu) {
            const mBtns = card.querySelectorAll('.rsvp-menu-btn');
            mBtns.forEach(b => b.classList.add('menu-pulse-error'));
            flashCeliacBox(card);
        }

        const emptyInput = (!n) ? inpN : ((!a) ? inpA : null);
        if (emptyInput) {
            emptyInput.focus();
        }
        centerElementInForm(card);
    }

    function validateRsvpFormCompletion() {
        const currentSlide = slides[currentIndex];
        const isFormSlide = currentSlide && (currentSlide.getAttribute('data-slide-id') === 'rsvp' || currentSlide.querySelector('.rsvp-form-container'));
        if (!isFormSlide) return true;

        const cards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id]'));
        for (const card of cards) {
            if (isGuestHalfReady(card)) {
                cards.forEach(c => {
                    if (c !== card) {
                        c.classList.remove('expanded');
                        const h = c.querySelector('.rsvp-card-header');
                        if (h) h.setAttribute('aria-expanded', 'false');
                    }
                });
                card.classList.add('expanded');
                const header = card.querySelector('.rsvp-card-header');
                if (header) header.setAttribute('aria-expanded', 'true');
                highlightHalfReadyCard(card);
                return false;
            }
        }
        return true;
    }

    function goToSlide(index) {
        if (slides.length === 0) return;
        if (index === currentIndex) {
            flushAutoSave();
            return;
        }
        if (index > currentIndex && !validateRsvpFormCompletion()) {
            return;
        }
        if (isNavigating || (Date.now() - lastNavTime < NAV_DEBOUNCE_MS)) return;
        isNavigating = true;
        lastNavTime = Date.now();
        document.body.classList.add('is-slide-transitioning');
        setTimeout(() => {
            isNavigating = false;
            document.body.classList.remove('is-slide-transitioning');
        }, NAV_DEBOUNCE_MS);

        handleFormSlideExit();
        if (index < 0) index = 0;
        if (index >= slides.length) index = slides.length - 1;

        currentIndex = index;
        elapsedTimeOnSlide = 0;
        isBuffering = false;
        updateUrlHash(currentIndex);
        showSlide(currentIndex);
        startSlideTimer();
        preloadNextSlide(currentIndex + 1);
    }

    function stopAutoplay() {
        clearTimers();
        updateProgressDisplay(100);
    }

    function nextSlide(fromUser = false) {
        if (currentIndex < slides.length - 1) {
            goToSlide(currentIndex + 1);
        } else {
            updateProgressDisplay(100);
        }
    }

    function prevSlide() {
        if (currentIndex > 0) {
            goToSlide(currentIndex - 1);
        } else {
            goToSlide(0);
        }
    }

    // ==============================================================
    // 👆 Tap & Desktop Button Handlers
    // ==============================================================
    let isSwiping = false;
    let lastSwipeTime = 0;

    function handleTap(direction) {
        if (isSwiping || isPullingToRefresh || (Date.now() - lastSwipeTime < 300)) return;
        if (direction === 'next') nextSlide(true);
        else prevSlide();
    }

    function isInteractiveElement(target) {
        if (!target) return false;
        if (target.closest('input, textarea, select, button, a, label, [role="button"], [contenteditable="true"]')) return true;
        if (target.closest('.top-bar, .top-bar-btn, .progress-bar-slot, [data-copy-val], .toast')) return true;
        if (target.closest('.rsvp-guest-card, .rsvp-payment-card, .upload-dropzone')) return true;
        return false;
    }

    if (tapLeft) {
        tapLeft.addEventListener('click', (e) => {
            e.stopPropagation();
            handleTap('prev');
        });
    }
    if (tapRight) {
        tapRight.addEventListener('click', (e) => {
            e.stopPropagation();
            handleTap('next');
        });
    }
    if (btnDesktopPrev) btnDesktopPrev.addEventListener('click', () => prevSlide());
    if (btnDesktopNext) btnDesktopNext.addEventListener('click', () => nextSlide(true));

    // Tap navigation on 52px edge zones (tapLeft, tapRight, and delegated container clicks on non-interactive areas)
    if (container) {
        container.addEventListener('click', (e) => {
            if (isInteractiveElement(e.target)) return;

            const rect = container.getBoundingClientRect();
            if (!rect || rect.width <= 0) return;
            const scale = rect.width / 390;
            const normalizedX = (e.clientX - rect.left) / scale;
            const normalizedY = (e.clientY - rect.top) / scale;

            // Ignore taps in the top bar zone (< 72px)
            if (normalizedY < 72) return;

            if (normalizedX <= 52) {
                handleTap('prev');
            } else if (normalizedX >= (390 - 52)) {
                handleTap('next');
            }
        });
    }

    // ==============================================================
    // 🔄 Mobile Pull to Refresh & Horizontal Swipe Engine
    // ==============================================================
    const ptrIndicator = document.getElementById('pullToRefreshIndicator');
    const ptrLabel = document.getElementById('ptrLabel');
    let isPullingToRefresh = false;
    let pullEligible = false;
    let isRefreshing = false;

    let holdTimeout = null;
    let touchStartX = 0;
    let touchStartY = 0;
    let touchStartTime = 0;

    function onHoldStart() {
        holdTimeout = setTimeout(() => {
            isPaused = true;
            const curSlide = slides[currentIndex];
            const curVid = curSlide ? curSlide.querySelector('video') : null;
            if (curVid && !curVid.paused) {
                curVid.pause();
                curVid.dataset.pausedByHold = 'true';
            }
        }, 200);
    }

    function onHoldEnd() {
        if (holdTimeout) clearTimeout(holdTimeout);
        isPaused = false;
        const curSlide = slides[currentIndex];
        const curVid = curSlide ? curSlide.querySelector('video') : null;
        if (curVid && curVid.dataset.pausedByHold === 'true') {
            delete curVid.dataset.pausedByHold;
            curVid.play().catch(() => {});
        }
    }

    if (container) {
        container.addEventListener('mousedown', onHoldStart);
        container.addEventListener('mouseup', onHoldEnd);

        container.addEventListener('touchstart', (e) => {
            if (isRefreshing || !e.touches || e.touches.length === 0) return;
            touchStartX = e.touches[0].clientX;
            touchStartY = e.touches[0].clientY;
            touchStartTime = Date.now();
            isSwiping = false;
            isPullingToRefresh = false;

            pullEligible = false;
            const isLastSlide = (currentIndex === slides.length - 1);
            if (!isLastSlide) {
                pullEligible = true;
            } else {
                const formScroll = document.querySelector('.rsvp-form-container');
                if (!formScroll || formScroll.scrollTop <= 5) {
                    pullEligible = true;
                }
            }

            onHoldStart();
        }, { passive: true });

        container.addEventListener('touchmove', (e) => {
            if (isRefreshing || !e.touches || e.touches.length === 0) return;
            const currentX = e.touches[0].clientX;
            const currentY = e.touches[0].clientY;
            const diffX = touchStartX - currentX;
            const diffY = currentY - touchStartY; // Positive when pulling DOWN

            if (Math.abs(diffX) > 15 && Math.abs(diffX) > Math.abs(diffY) * 1.2) {
                isSwiping = true;
                if (holdTimeout) clearTimeout(holdTimeout);
                isPaused = false;
            }

            // Pull to refresh downward gesture (diffY > 15 and downward dominant on mobile)
            if (pullEligible && diffY > 15 && diffY > Math.abs(diffX) * 0.8 && isMobileDevice) {

                isPullingToRefresh = true;
                if (holdTimeout) clearTimeout(holdTimeout);
                isPaused = false;

                const pullOffset = Math.min(diffY * 0.55, 80);
                if (ptrIndicator) {
                    ptrIndicator.style.transform = `translate(-50%, ${pullOffset}px)`;
                    ptrIndicator.classList.add('visible');

                    if (diffY >= 50) {
                        ptrIndicator.classList.add('ready');
                        if (ptrLabel) ptrLabel.textContent = 'Soltá para recargar';
                    } else {
                        ptrIndicator.classList.remove('ready');
                        if (ptrLabel) ptrLabel.textContent = 'Deslizá para recargar';
                    }
                }
            }
        }, { passive: true });

        container.addEventListener('touchend', (e) => {
            onHoldEnd();
            if (isRefreshing || !e.changedTouches || e.changedTouches.length === 0) return;

            const touchEndX = e.changedTouches[0].clientX;
            const touchEndY = e.changedTouches[0].clientY;
            const diffX = touchStartX - touchEndX;
            const diffY = touchEndY - touchStartY;
            const duration = Date.now() - touchStartTime;

            // Handle Pull to Refresh on release
            if (isPullingToRefresh && ptrIndicator) {
                if (diffY >= 50) {
                    isRefreshing = true;
                    ptrIndicator.classList.remove('ready');
                    ptrIndicator.classList.add('refreshing');
                    if (ptrLabel) ptrLabel.textContent = 'Recargando...';
                    ptrIndicator.style.transform = 'translate(-50%, 60px)';
                    setTimeout(() => {
                        const url = new URL(window.location.href);
                        url.searchParams.set('_t', Date.now());
                        window.location.replace(url.toString());
                    }, 350);
                    return;
                } else {
                    ptrIndicator.style.transform = 'translate(-50%, -120px)';
                    ptrIndicator.classList.remove('visible', 'ready');
                    isPullingToRefresh = false;
                }
            }

            // Detect horizontal swipe: distance >= 30px, horizontal dominance, within 800ms
            const minSwipeDistance = 30;
            const isHorizontalDominant = Math.abs(diffX) >= minSwipeDistance && Math.abs(diffX) > Math.abs(diffY) * 1.2;
            if (isHorizontalDominant && duration < 800) {
                isSwiping = true;
                lastSwipeTime = Date.now();
                if (diffX > 0) {
                    nextSlide(true);
                } else {
                    prevSlide();
                }
            }

            setTimeout(() => { isSwiping = false; }, 60);
        }, { passive: true });

        container.addEventListener('touchcancel', () => {
            onHoldEnd();
            isSwiping = false;
            isPullingToRefresh = false;
            if (ptrIndicator) {
                ptrIndicator.style.transform = 'translate(-50%, -120px)';
                ptrIndicator.classList.remove('visible', 'ready');
            }
        });
    }

    // Keyboard navigation
    document.addEventListener('keydown', (e) => {
        if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
        if (e.key === 'ArrowRight' || e.key === ' ') {
            e.preventDefault();
            nextSlide(true);
        } else if (e.key === 'ArrowLeft') {
            e.preventDefault();
            prevSlide();
        }
    });

    function showToast(msg) {
        if (!toast) return;
        toast.textContent = msg;
        toast.classList.add('show');
        setTimeout(() => { toast.classList.remove('show'); }, 2500);
    }

    // Live Countdown
    const TARGET_DATE_OBJ = new Date('2027-03-19T18:00:00-03:00');
    const TARGET_DATE = TARGET_DATE_OBJ.getTime();

    function getCalendarMonthsAndDays(nowDate, targetDate) {
        if (nowDate >= targetDate) return { months: 0, days: 0 };
        let temp = new Date(nowDate.getTime());
        let months = 0;
        while (true) {
            let nextMonth = new Date(temp.getFullYear(), temp.getMonth() + 1, temp.getDate(), temp.getHours(), temp.getMinutes(), temp.getSeconds());
            if (nextMonth <= targetDate) {
                temp = nextMonth;
                months++;
            } else {
                break;
            }
        }
        let diffMs = targetDate - temp;
        let days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
        return { months, days };
    }

    function calculateCountdownUnits(targetDateStr, precision = 'seconds') {
        const targetDate = new Date(targetDateStr);
        const now = new Date();
        const distance = targetDate.getTime() - now.getTime();

        if (distance <= 0 || isNaN(distance)) {
            const fallbackUnits = [];
            fallbackUnits.push({ key: 'hours', label: 'HORAS', value: '00' });
            if (precision === 'minutes' || precision === 'seconds') {
                fallbackUnits.push({ key: 'minutes', label: 'MIN', value: '00' });
            }
            if (precision === 'seconds') {
                fallbackUnits.push({ key: 'seconds', label: 'SEG', value: '00' });
            }
            return fallbackUnits;
        }

        // Calendar months + remaining days
        let temp = new Date(now.getTime());
        let months = 0;
        while (true) {
            let nextMonth = new Date(temp.getFullYear(), temp.getMonth() + 1, temp.getDate(), temp.getHours(), temp.getMinutes(), temp.getSeconds());
            if (nextMonth <= targetDate) {
                temp = nextMonth;
                months++;
            } else {
                break;
            }
        }
        let remMs = targetDate.getTime() - temp.getTime();
        let days = Math.floor(remMs / (1000 * 60 * 60 * 24));
        let hours = Math.floor((distance % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60));
        let minutes = Math.floor((distance % (1000 * 60 * 60)) / (1000 * 60));
        let seconds = Math.floor((distance % (1000 * 60)) / 1000);

        const units = [];
        // Cascade disappearance: if months == 0, months disappears!
        if (months > 0) {
            units.push({ key: 'months', label: 'meses', value: String(months).padStart(2, '0') });
        }
        // If months > 0 or days > 0, include days
        if (months > 0 || days > 0) {
            units.push({ key: 'days', label: 'días', value: String(days).padStart(2, '0') });
        }

        // Maximum precision cutoff
        if (precision === 'days') {
            if (units.length === 0) {
                units.push({ key: 'days', label: 'días', value: '00' });
            }
        } else if (precision === 'hours') {
            units.push({ key: 'hours', label: 'horas', value: String(hours).padStart(2, '0') });
        } else if (precision === 'minutes') {
            units.push({ key: 'hours', label: 'horas', value: String(hours).padStart(2, '0') });
            units.push({ key: 'minutes', label: 'min', value: String(minutes).padStart(2, '0') });
        } else { // 'seconds'
            units.push({ key: 'hours', label: 'horas', value: String(hours).padStart(2, '0') });
            units.push({ key: 'minutes', label: 'min', value: String(minutes).padStart(2, '0') });
            units.push({ key: 'seconds', label: 'seg', value: String(seconds).padStart(2, '0') });
        }

        if (units.length === 0) {
            units.push({ key: 'hours', label: 'horas', value: '00' });
            if (precision === 'minutes' || precision === 'seconds') {
                units.push({ key: 'minutes', label: 'min', value: '00' });
            }
            if (precision === 'seconds') {
                units.push({ key: 'seconds', label: 'seg', value: '00' });
            }
        }

        return units;
    }

    function updateCountdown() {
        const now = new Date();
        const nowMs = now.getTime();
        const distance = TARGET_DATE - nowMs;

        // Dynamic countdown stickers across all slides
        document.querySelectorAll('.dynamic-countdown-sticker').forEach(sticker => {
            const targetIso = sticker.getAttribute('data-target-date') || '2027-03-19T18:00';
            const precision = sticker.getAttribute('data-precision') || 'seconds';
            const grid = sticker.querySelector('.countdown-sticker-grid');
            if (!grid) return;

            const units = calculateCountdownUnits(targetIso, precision);
            let html = '';
            units.forEach((u, idx) => {
                if (idx > 0) {
                    html += `<div class="countdown-sticker-sep">:</div>`;
                }
                const digitsHtml = String(u.value).split('').map(d => `<span class="countdown-digit">${d}</span>`).join('');
                html += `
                    <div class="countdown-sticker-unit" data-unit="${u.key}">
                        <div class="countdown-sticker-box">${digitsHtml}</div>
                        <span class="countdown-sticker-label">${u.label}</span>
                    </div>
                `;
            });
            grid.innerHTML = html;
        });

        // Legacy sticker countdown elements (lugar slide fallback)
        const sMonth = document.getElementById('cdStickerMonth');
        const sDay = document.getElementById('cdStickerDay');
        const sHour = document.getElementById('cdStickerHour');
        const sMin = document.getElementById('cdStickerMin');
        const sSec = document.getElementById('cdStickerSec');

        if (distance <= 0) {
            if (sMonth && sDay && sHour && sMin && sSec) {
                const zeroDigits = '<span class="countdown-digit">0</span><span class="countdown-digit">0</span>';
                sMonth.innerHTML = zeroDigits;
                sDay.innerHTML = zeroDigits;
                sHour.innerHTML = zeroDigits;
                sMin.innerHTML = zeroDigits;
                sSec.innerHTML = zeroDigits;
            }
            return;
        }

        const hours = Math.floor((distance % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60));
        const minutes = Math.floor((distance % (1000 * 60 * 60)) / (1000 * 60));
        const seconds = Math.floor((distance % (1000 * 60)) / 1000);

        if (sMonth && sDay && sHour && sMin && sSec) {
            const { months, days: remDays } = getCalendarMonthsAndDays(now, TARGET_DATE_OBJ);
            const formatDigits = (val) => String(val).padStart(2, '0').split('').map(d => `<span class="countdown-digit">${d}</span>`).join('');
            sMonth.innerHTML = formatDigits(months);
            sDay.innerHTML = formatDigits(remDays);
            sHour.innerHTML = formatDigits(hours);
            sMin.innerHTML = formatDigits(minutes);
            sSec.innerHTML = formatDigits(seconds);
        }
    }

    // ==============================================================
    // 💾 RSVP Auto-Save Engine
    // ==============================================================
    function getGuestPayload(card) {
        const guestId = card.getAttribute('data-guest-id');
        // Support expandable rsvp-guest-card and rsvp-guest-row elements
        if (card.classList.contains('rsvp-guest-card') || card.classList.contains('rsvp-guest-row')) {
            const conf = card.getAttribute('data-status') || '';
            const inputNombre = card.querySelector(`input[name="nombre_${guestId}"]`);
            const inputApellido = card.querySelector(`input[name="apellido_${guestId}"]`);
            const selectedMenuBtn = card.querySelector('.rsvp-menu-btn.selected');
            const selectedMenu = selectedMenuBtn ? (selectedMenuBtn.getAttribute('data-menu') || '') : '';
            const celiacCheck = card.querySelector(`input[name="celiaco_${guestId}"]`);
            const isCeliac = celiacCheck ? celiacCheck.checked : false;

            const nombreVal = inputNombre !== null ? inputNombre.value.trim() : '';
            const apellidoVal = inputApellido !== null ? inputApellido.value.trim() : '';
            const canConfirm = (conf !== 'si') || Boolean(nombreVal && apellidoVal && selectedMenu);

            const payload = {
                confirmacion: canConfirm ? conf : ''
            };
            if (inputNombre !== null) {
                payload.nombre = nombreVal;
            }
            if (inputApellido !== null) {
                payload.apellido = apellidoVal;
            }
            payload.pa = selectedMenu;
            payload.ap = selectedMenu;
            payload.pa_general = (selectedMenu === 'general') ? 'si' : '';
            payload.pa_vegetariano = (selectedMenu === 'vegetariano') ? 'si' : '';
            payload.pa_vegano = (selectedMenu === 'vegano') ? 'si' : '';
            payload.celiaco = isCeliac ? 'si' : '';
            payload.pa_celiaco = isCeliac ? 'si' : '';

            return payload;
        }

        const radioChecked = card.querySelector(`input[name="asistencia_${guestId}"]:checked`);
        const asistencia = radioChecked ? radioChecked.value : '';
        const selectedMenu = card.querySelector(`input[name="menu_${guestId}"]:checked`)?.value || '';
        const isCeliac = card.querySelector(`input[name="celiaco_${guestId}"]`)?.checked;
        const inputNombre = card.querySelector(`input[name="nombre_${guestId}"]`);
        const inputApellido = card.querySelector(`input[name="apellido_${guestId}"]`);

        return {
            nombre: inputNombre ? inputNombre.value.trim() : '',
            apellido: inputApellido ? inputApellido.value.trim() : '',
            confirmacion: asistencia,
            pa: selectedMenu,
            ap: selectedMenu,
            celiaco: isCeliac ? 'si' : '',
            pa_general: (selectedMenu === 'general') ? 'si' : '',
            pa_vegetariano: (selectedMenu === 'vegetariano') ? 'si' : '',
            pa_vegano: (selectedMenu === 'vegano') ? 'si' : '',
            pa_celiaco: isCeliac ? 'si' : ''
        };
    }


    function setAutoSaveState(state, text) {
        const autoSaveStatus = document.getElementById('autoSaveStatus');
        const autoSaveIcon = document.getElementById('autoSaveIcon');
        const autoSaveText = document.getElementById('autoSaveText');
        if (!autoSaveStatus) return;
        autoSaveStatus.className = 'autosave-status ' + state;
        if (state === 'saving') {
            if (autoSaveIcon) autoSaveIcon.textContent = '⏳';
            if (autoSaveText) autoSaveText.textContent = text || 'Guardando cambios...';
        } else if (state === 'saved') {
            if (autoSaveIcon) autoSaveIcon.textContent = '✓';
            if (autoSaveText) autoSaveText.textContent = text || 'Cambios guardados automáticamente';
        } else if (state === 'error') {
            if (autoSaveIcon) autoSaveIcon.textContent = '⚠️';
            if (autoSaveText) autoSaveText.textContent = text || 'Error al guardar. Reintentando...';
        }
    }

    // ==============================================================
    // 😿 Gato Triste Dynamic Slide Engine
    // ==============================================================
    function checkAllRejected() {
        const cards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-guest-row[data-guest-id], .rsvp-card[data-guest-id]'));
        if (cards.length === 0) return false;
        return cards.every(card => {
            if (card.hasAttribute('data-status')) {
                return (card.getAttribute('data-status') === 'no');
            }
            const guestId = card.getAttribute('data-guest-id');
            const checked = card.querySelector(`input[name="asistencia_${guestId}"]:checked`);
            return checked && checked.value === 'no';
        });
    }

    function checkHasPending() {
        const cards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-guest-row[data-guest-id], .rsvp-card[data-guest-id]'));
        if (cards.length === 0) return false;
        return cards.some(card => {
            if (card.hasAttribute('data-status')) {
                const st = card.getAttribute('data-status') || '';
                return st !== 'si' && st !== 'no';
            }
            const guestId = card.getAttribute('data-guest-id');
            const checked = card.querySelector(`input[name="asistencia_${guestId}"]:checked`);
            const val = checked ? checked.value : '';
            return val !== 'si' && val !== 'no';
        });
    }

    function updateSlideList() {
        const slidesContainer = document.getElementById('storySlides');
        if (!slidesContainer) return;
        const activeSlideEl = slidesContainer.querySelector('.story-slide.active');
        const hiddenSlides = Array.from(slidesContainer.querySelectorAll('.story-slide[data-hidden="true"], .story-slide[data-slide-id="triste"]'));
        const allRejected = checkAllRejected();
        hiddenSlides.forEach(hSlide => {
            hSlide.style.display = allRejected ? '' : 'none';
            if (!allRejected) {
                hSlide.classList.remove('active');
                hSlide.style.opacity = '0';
                hSlide.style.visibility = 'hidden';
            } else {
                hSlide.style.opacity = '';
                hSlide.style.visibility = '';
            }
        });
        const pendingSlides = Array.from(slidesContainer.querySelectorAll('.story-slide[data-require-pending="true"]'));
        const hasPending = checkHasPending();
        pendingSlides.forEach(pSlide => {
            pSlide.style.display = hasPending ? '' : 'none';
            if (!hasPending) {
                pSlide.classList.remove('active');
                pSlide.style.opacity = '0';
                pSlide.style.visibility = 'hidden';
            } else {
                pSlide.style.opacity = '';
                pSlide.style.visibility = '';
            }
        });
        slides = Array.from(slidesContainer.querySelectorAll('.story-slide')).filter(s => s.style.display !== 'none');
        if (activeSlideEl && slides.includes(activeSlideEl)) {
            currentIndex = slides.indexOf(activeSlideEl);
        } else if (currentIndex >= slides.length) {
            currentIndex = Math.max(0, slides.length - 1);
        }
        buildProgressBars();
        showSlide(currentIndex);
    }

    async function flushAutoSave() {
        if (autoSaveTimer) {
            clearTimeout(autoSaveTimer);
            autoSaveTimer = null;
        }
        if (dirtyGuests.size === 0 || isSaving) return;

        const guestIdsToSave = Array.from(dirtyGuests);
        const actualToSave = [];
        for (const guestId of guestIdsToSave) {
            const card = document.querySelector(`[data-guest-id="${guestId}"]`);
            if (!card) {
                dirtyGuests.delete(guestId);
                continue;
            }
            const payload = getGuestPayload(card);
            const currentStr = JSON.stringify(payload);
            if (currentStr === savedGuestStates[guestId]) {
                dirtyGuests.delete(guestId);
            } else {
                actualToSave.push({ guestId, card, payload, currentStr });
            }
        }

        if (actualToSave.length === 0) {
            if (dirtyGuests.size === 0) {
                setAutoSaveState('saved', 'Respuestas sincronizadas');
            }
            return;
        }

        isSaving = true;
        setAutoSaveState('saving', 'Guardando respuestas...');
        let allOk = true;

        for (const item of actualToSave) {
            try {
                const res = await fetch(`/invitados/${item.guestId}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(item.payload),
                    keepalive: true
                });
                if (res.ok) {
                    savedGuestStates[item.guestId] = item.currentStr;
                    dirtyGuests.delete(item.guestId);
                    const chipDot = document.querySelector(`[data-chip-guest-id="${item.guestId}"] .status-dot`);
                    if (chipDot) {
                        chipDot.className = 'status-dot ' + (item.payload.confirmacion || 'pending');
                    }
                } else {
                    allOk = false;
                }
            } catch (err) {
                allOk = false;
            }
        }

        isSaving = false;

        if (dirtyGuests.size > 0) {
            flushAutoSave();
            return;
        }

        if (allOk) {
            setAutoSaveState('saved', 'Cambios guardados automáticamente');
            const allRejected = checkAllRejected();
            updateSlideList();
            if (allRejected) {
                const tristeIdx = slides.findIndex(s => s.getAttribute('data-slide-id') === 'triste');
                if (tristeIdx !== -1 && currentIndex !== tristeIdx) {
                    setTimeout(() => {
                        if (checkAllRejected() && currentIndex !== tristeIdx) {
                            goToSlide(tristeIdx);
                        }
                    }, 500);
                }
            }
        } else {
            setAutoSaveState('error', 'Error al guardar. Se reintentará...');
            setTimeout(flushAutoSave, AUTOSAVE_CONFIG.RETRY_DELAY_MS);
        }
    }

    function queueAutoSave(guestId, delay = AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS) {
        dirtyGuests.add(guestId);
        setAutoSaveState('saving', 'Guardando cambios...');
        if (autoSaveTimer) clearTimeout(autoSaveTimer);
        autoSaveTimer = setTimeout(flushAutoSave, delay);
    }

    function updateDietIcons(card) {
        const guestId = card.getAttribute('data-guest-id');
        const iconsContainer = card.querySelector(`#diet_icons_${guestId}`);
        if (!iconsContainer) return;

        const radioAsistencia = card.querySelector(`input[name="asistencia_${guestId}"]:checked`);
        const asistencia = radioAsistencia ? radioAsistencia.value : '';

        if (asistencia !== 'si') {
            iconsContainer.innerHTML = '';
            return;
        }

        const selectedMenu = card.querySelector(`input[name="menu_${guestId}"]:checked`)?.value || 'general';
        const isCeliac = card.querySelector(`input[name="celiaco_${guestId}"]`)?.checked;

        let html = '';
        if (selectedMenu === 'vegano') {
            html += '<span class="diet-mini-badge" title="Vegano">🌱 Vegano</span>';
        } else if (selectedMenu === 'vegetariano') {
            html += '<span class="diet-mini-badge" title="Vegetariano">🥗 Vegetariano</span>';
        } else {
            html += '<span class="diet-mini-badge" title="General">🍽️ General</span>';
        }

        if (isCeliac) {
            html += ' <span class="diet-mini-badge badge-celiac" title="Celíaco / Sin Gluten">🌾 Celíaco</span>';
        }

        iconsContainer.innerHTML = html;
    }

    // ==============================================================
    // 💳 Payment Calculation & Proof of Payment Upload
    // ==============================================================
    function getInvitationToken() {
        const container = document.getElementById('storyContainer');
        if (container && container.dataset.token) return container.dataset.token;
        const match = window.location.pathname.match(/(?:^\/(?:i|invitacion)\/|^\/)([^/]+)/);
        return match ? match[1] : '';
    }

    function flushGoogleSheetsCache() {
        const token = getInvitationToken();
        if (!token) return;
        try {
            fetch(`/${encodeURIComponent(token)}/flush`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                keepalive: true
            }).catch(() => { });
        } catch (e) { }
    }

    function handleFormSlideExit() {
        // Capture active input if user is still typing in one
        const activeInput = document.activeElement;
        if (activeInput && activeInput.tagName === 'INPUT') {
            const card = activeInput.closest('.rsvp-guest-card[data-guest-id]');
            if (card) {
                const gid = card.getAttribute('data-guest-id');
                if (gid) dirtyGuests.add(gid);
            }
        }

        if (dirtyGuests.size > 0 || isSaving) {
            flushAutoSave();
        }
        flushGoogleSheetsCache();
    }
    function parseCurrencyAmount(val) {
        if (!val) return 0;
        let s = String(val).trim().replace(/[^\d,\.]/g, '');
        if (!s) return 0;
        if (s.includes(',') && s.includes('.')) {
            s = s.replace(/\./g, '').replace(',', '.');
        } else if (s.includes(',')) {
            s = s.replace(',', '.');
        } else if (s.includes('.')) {
            const parts = s.split('.');
            if (parts.length > 1 && parts.slice(1).every(p => p.length === 3)) {
                s = parts.join('');
            }
        }
        const n = parseFloat(s);
        return isNaN(n) ? 0 : n;
    }

    function formatCurrency(val) {
        if (val === null || val === undefined || isNaN(val)) return '';
        const num = Math.round(val);
        return '$' + num.toLocaleString('es-AR');
    }

    function findScrollParent(element) {
        if (!element) return null;
        let parent = element.parentElement;
        while (parent && parent !== document.body && parent !== document.documentElement) {
            const style = window.getComputedStyle(parent);
            const overflowY = style.overflowY;
            if (overflowY === 'auto' || overflowY === 'scroll') {
                return parent;
            }
            parent = parent.parentElement;
        }
        return document.querySelector('.slide-el-form') || document.scrollingElement || document.documentElement;
    }

    function centerElementInForm(target) {
        if (!target) return;
        const container = findScrollParent(target);
        if (!container) return;

        const containerRect = container.getBoundingClientRect();
        const targetRect = target.getBoundingClientRect();
        const currentScrollTop = container.scrollTop;
        const targetTop = (targetRect.top - containerRect.top) + currentScrollTop;
        const targetHeight = target.offsetHeight;
        const containerHeight = container.clientHeight;

        let desiredScroll;
        if (targetHeight >= containerHeight) {
            desiredScroll = targetTop - 10;
        } else {
            desiredScroll = targetTop - (containerHeight - targetHeight) / 2;
        }

        const maxScroll = Math.max(0, container.scrollHeight - containerHeight);
        const finalScroll = Math.max(0, Math.min(desiredScroll, maxScroll));

        container.scrollTo({
            top: Math.round(finalScroll),
            behavior: 'smooth'
        });
    }

    let isRsvpInitialized = false;

    function updatePaymentSection() {
        const paymentSection = document.getElementById('rsvpPaymentSection');
        const breakdownEl = document.getElementById('paymentBreakdown');
        if (!paymentSection || !breakdownEl) return;

        const aliasBadge = paymentSection.querySelector('.payment-alias-center-row') || paymentSection.querySelector('.payment-alias-badge');
        const uploadWrapper = document.getElementById('rsvpUploadWrapper');

        const wasHidden = (paymentSection.style.display === 'none' || !paymentSection.offsetParent);

        const cards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-card[data-guest-id]'));
        let unpaidTotal = 0;
        let hasAnyReservaAmount = false;
        const attendingItems = [];

        cards.forEach(card => {
            const status = card.getAttribute('data-status') || '';
            const rawMonto = card.getAttribute('data-monto') || '';
            const monto = parseCurrencyAmount(rawMonto);
            const rawPagado = (card.getAttribute('data-pagado') || '').trim();
            let paidAmount = 0;
            if (rawPagado && !['no', 'false', '0'].includes(rawPagado.toLowerCase())) {
                paidAmount = /\d/.test(rawPagado) ? parseCurrencyAmount(rawPagado) : monto;
            }
            const isInvitado = (monto === 0);
            const remaining = Math.max(0, monto - paidAmount);
            const isPaid = !isInvitado && remaining === 0;

            const isConfirmedOrPending = (status !== 'no');
            if (isConfirmedOrPending) {
                if (monto > 0) {
                    hasAnyReservaAmount = true;
                }
                const nInput = card.querySelector('input[name^="nombre_"]');
                const aInput = card.querySelector('input[name^="apellido_"]');
                const nameEl = card.querySelector('.rsvp-guest-name') || card.querySelector('.guest-header-name');
                let name = (nInput && nInput.value.trim())
                    ? `${nInput.value.trim()} ${aInput ? aInput.value.trim() : ''}`.trim()
                    : (nameEl ? nameEl.textContent.trim() : 'Acompañante');
                if (!name || name.toLowerCase() === 'invitado') name = 'Acompañante';

                attendingItems.push({ name, monto, paidAmount, remaining, isPaid, isInvitado });
                if (!isPaid && !isInvitado) {
                    unpaidTotal += remaining;
                }
            }
        });

        if (!hasAnyReservaAmount || attendingItems.length === 0) {
            paymentSection.style.display = 'none';
            const payCard = paymentSection.querySelector('.rsvp-payment-card');
            if (payCard) payCard.classList.remove('focused-highlight');
            return;
        }

        // Case 1: All attending guests have their payment registered
        if (unpaidTotal === 0) {
            let rowsHtml = '';
            attendingItems.forEach(item => {
                let badgeHtml = '';
                if (item.isInvitado) {
                    badgeHtml = '<span class="payment-invitado-badge">✨ $0</span>';
                } else {
                    badgeHtml = '<span class="payment-paid-badge">✓ Pagado</span>';
                }
                rowsHtml += `
                    <div class="payment-breakdown-row">
                        <span>${item.name}</span>
                        ${badgeHtml}
                    </div>
                `;
            });
            rowsHtml += `
                <div class="payment-registered-card">
                    <span class="payment-registered-icon">✓</span>
                    <span>Pago registrado</span>
                </div>
            `;
            breakdownEl.innerHTML = rowsHtml;
            if (aliasBadge) aliasBadge.style.display = 'none';
            if (uploadWrapper) uploadWrapper.style.display = 'none';
            paymentSection.style.display = 'block';
            return;
        }

        // Case 2: At least one attending guest has pending payment
        let rowsHtml = '';
        attendingItems.forEach(item => {
            let amountHtml = '';
            if (item.isInvitado) {
                amountHtml = '<span class="payment-invitado-badge">✨ $0</span>';
            } else if (item.isPaid) {
                amountHtml = '<span class="payment-paid-badge">✓ Pagado</span>';
            } else if (item.paidAmount > 0) {
                amountHtml = `<span>Resta ${formatCurrency(item.remaining)}</span>`;
            } else {
                amountHtml = `<span>${formatCurrency(item.remaining)}</span>`;
            }
            rowsHtml += `
                <div class="payment-breakdown-row">
                    <span>${item.name}</span>
                    ${amountHtml}
                </div>
            `;
        });
        rowsHtml += `
            <div class="payment-total-row">
                <span>Total</span>
                <span>${formatCurrency(unpaidTotal)}</span>
            </div>
        `;
        breakdownEl.innerHTML = rowsHtml;
        if (aliasBadge) aliasBadge.style.display = '';
        if (uploadWrapper) uploadWrapper.style.display = '';
        paymentSection.style.display = 'block';
        requestAnimationFrame(updateRsvpScrollHint);
    }

    function initComprobanteUploader() {
        const fileInput = document.getElementById('comprobanteFileInput');
        const uploadPrompt = document.getElementById('uploadPrompt');
        const uploadPromptLabel = document.getElementById('uploadPromptPrimaryLabel');
        const uploadProgress = document.getElementById('uploadProgress');
        const uploadedList = document.getElementById('uploadedComprobantesList');
        const rsvpForm = document.getElementById('storyRsvpForm');

        if (!fileInput || !uploadPrompt || !rsvpForm) return;

        let uploadedUrls = [];
        try {
            const rawJson = rsvpForm.getAttribute('data-existing-comprobantes');
            if (rawJson) {
                const parsed = JSON.parse(rawJson);
                if (Array.isArray(parsed)) {
                    uploadedUrls = parsed.filter(Boolean);
                }
            }
        } catch (e) {
            uploadedUrls = [];
        }
        if (uploadedUrls.length === 0) {
            const single = rsvpForm.getAttribute('data-existing-comprobante') || '';
            if (single) {
                uploadedUrls = single.split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
            }
        }

        const maxComprobantes = Math.max(1, parseInt(rsvpForm.getAttribute('data-max-comprobantes') || '1', 10) || 1);

        function renderComprobantesState(urls) {
            uploadedUrls = Array.isArray(urls) ? urls.filter(Boolean) : [];
            const joined = uploadedUrls.join('\n');
            rsvpForm.setAttribute('data-existing-comprobante', joined);
            rsvpForm.setAttribute('data-existing-comprobantes', JSON.stringify(uploadedUrls));
            document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-card[data-guest-id]').forEach(c => {
                c.setAttribute('data-comprobante', joined);
            });

            if (uploadedList) {
                uploadedList.innerHTML = '';
                if (uploadedUrls.length > 0) {
                    uploadedUrls.forEach((url, idx) => {
                        const rawName = (url.split('/').pop() || '').trim();
                        const labelText = rawName || `Comprobante ${idx + 1} recibido`;

                        const row = document.createElement('div');
                        row.className = 'upload-success-state';

                        const left = document.createElement('div');
                        left.className = 'upload-success-left';

                        const badge = document.createElement('span');
                        badge.className = 'upload-success-badge';
                        badge.textContent = '✓';

                        const label = document.createElement('span');
                        label.className = 'upload-success-label';
                        label.textContent = labelText;
                        label.title = labelText;

                        left.appendChild(badge);
                        left.appendChild(label);
                        row.appendChild(left);
                        uploadedList.appendChild(row);
                    });
                    uploadedList.style.display = 'flex';
                } else {
                    uploadedList.style.display = 'none';
                }
            }

            if (uploadProgress) uploadProgress.style.display = 'none';

            if (uploadedUrls.length < maxComprobantes) {
                if (uploadPromptLabel) {
                    uploadPromptLabel.textContent = uploadedUrls.length > 0
                        ? 'Subir otro comprobante'
                        : 'Subir comprobante de pago';
                }
                uploadPrompt.style.display = 'block';
            } else {
                uploadPrompt.style.display = 'none';
            }
        }

        // Initialize state from existing comprobantes
        renderComprobantesState(uploadedUrls);

        // Click on dropzone opens file picker
        uploadPrompt.addEventListener('click', (e) => {
            e.stopPropagation();
            fileInput.click();
        });
        uploadPrompt.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                e.stopPropagation();
                fileInput.click();
            }
        });

        // Handle file change
        fileInput.addEventListener('change', async () => {
            const file = fileInput.files && fileInput.files[0];
            if (!file) return;

            const ext = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
            const allowedExts = ['.pdf', '.jpg', '.jpeg', '.png', '.webp'];
            if (!allowedExts.includes(ext)) {
                showToast('Formato no permitido. Subí PDF o foto (JPG, PNG).');
                fileInput.value = '';
                return;
            }

            const maxSize = 15 * 1024 * 1024; // 15MB
            if (file.size > maxSize) {
                showToast('El archivo es demasiado grande (máximo 15MB)');
                fileInput.value = '';
                return;
            }

            const token = getInvitationToken();
            if (!token) {
                showToast('Error: No se encontró el token de la invitación');
                fileInput.value = '';
                return;
            }

            uploadPrompt.style.display = 'none';
            if (uploadProgress) uploadProgress.style.display = 'flex';

            const formData = new FormData();
            formData.append('file', file);

            try {
                const res = await fetch(`/${encodeURIComponent(token)}/comprobante`, {
                    method: 'POST',
                    body: formData
                });
                const data = await res.json();

                if (res.ok && data.ok) {
                    const nextUrls = Array.isArray(data.urls) ? data.urls : [...uploadedUrls, data.url];
                    renderComprobantesState(nextUrls);
                    showToast('¡Comprobante subido con éxito!');
                } else {
                    showToast(data.error || 'Error al subir comprobante');
                    renderComprobantesState(uploadedUrls);
                }
            } catch (err) {
                console.error('Error uploading comprobante:', err);
                showToast('Error de conexión al subir comprobante');
                renderComprobantesState(uploadedUrls);
            } finally {
                fileInput.value = '';
            }
        });
    }

    function updateRsvpScrollHint() {
        const formContainer = document.querySelector('.rsvp-form-container');
        const hintWrap = document.getElementById('rsvpScrollHintWrap');
        const topHintWrap = document.getElementById('rsvpScrollTopHintWrap');
        if (!formContainer) return;

        if (hintWrap) {
            const remaining = formContainer.scrollHeight - formContainer.scrollTop - formContainer.clientHeight;
            if (formContainer.clientHeight > 0 && remaining > 14) {
                hintWrap.classList.add('visible');
            } else {
                hintWrap.classList.remove('visible');
            }
        }

        if (topHintWrap) {
            if (formContainer.clientHeight > 0 && formContainer.scrollTop > 14) {
                topHintWrap.classList.add('visible');
            } else {
                topHintWrap.classList.remove('visible');
            }
        }
    }

    function initRsvpScrollHint() {
        const formContainer = document.querySelector('.rsvp-form-container');
        const hintWrap = document.getElementById('rsvpScrollHintWrap');
        const hintBtn = document.getElementById('rsvpScrollHint');
        const topHintBtn = document.getElementById('rsvpScrollTopHint');
        const rsvpForm = document.getElementById('storyRsvpForm');
        if (!formContainer || !hintWrap || !hintBtn) return;

        formContainer.addEventListener('scroll', updateRsvpScrollHint, { passive: true });
        window.addEventListener('resize', updateRsvpScrollHint, { passive: true });

        if (typeof ResizeObserver !== 'undefined' && rsvpForm) {
            const ro = new ResizeObserver(() => {
                updateRsvpScrollHint();
            });
            ro.observe(rsvpForm);
            ro.observe(formContainer);
        }

        hintBtn.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            formContainer.scrollBy({ top: 180, behavior: 'smooth' });
        });

        if (topHintBtn) {
            topHintBtn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                formContainer.scrollBy({ top: -180, behavior: 'smooth' });
            });
        }

        requestAnimationFrame(updateRsvpScrollHint);
    }

    function bindInteractiveEvents() {
        // Edit RSVP Button on GatoTriste slide
        const btnEditRsvp = document.getElementById('btnEditRsvp');
        if (btnEditRsvp) {
            btnEditRsvp.onclick = (e) => {
                e.preventDefault();
                e.stopPropagation();
                let rsvpIdx = slides.findIndex(s => s.getAttribute('data-slide-id') === 'rsvp');
                if (rsvpIdx === -1) {
                    rsvpIdx = slides.findIndex(s => s.querySelector('.rsvp-form-container'));
                }
                if (rsvpIdx !== -1) {
                    goToSlide(rsvpIdx);
                }
            };
        }

        // Desktop miniature previews click to jump
        slides.forEach((s) => {
            s.onclick = (e) => {
                if (isNavigating || (Date.now() - lastNavTime < NAV_DEBOUNCE_MS)) {
                    e.stopPropagation();
                    return;
                }
                const targetIdx = slides.indexOf(s);
                if (targetIdx !== -1 && targetIdx !== currentIndex) {
                    e.stopPropagation();
                    goToSlide(targetIdx);
                }
            };
        });

        // Full-Screen Copy Feedback Celebration
        const copyOverlay = document.getElementById('copyCelebrationOverlay');
        const copyValBadge = document.getElementById('copyCelebrationVal');
        let copyCelebrationTimeout = null;

        function triggerCopyCelebration(targetEl, val) {
            // Haptic vibration feedback
            if (navigator.vibrate) {
                try { navigator.vibrate(40); } catch (_) { }
            }

            if (!copyOverlay) {
                showToast(`¡Copiado: ${val}!`);
                return;
            }

            if (copyCelebrationTimeout) {
                clearTimeout(copyCelebrationTimeout);
                copyCelebrationTimeout = null;
            }

            if (copyValBadge) {
                copyValBadge.textContent = val;
                copyValBadge.style.display = val ? 'inline-block' : 'none';
            }

            // Calculate origin relative to story container
            let pctX = 50;
            let pctY = 50;
            if (targetEl && targetEl.getBoundingClientRect) {
                const btnRect = targetEl.getBoundingClientRect();
                const contRect = (container || document.body).getBoundingClientRect();
                if (contRect.width > 0 && contRect.height > 0) {
                    pctX = Math.round(((btnRect.left + btnRect.width / 2 - contRect.left) / contRect.width) * 100);
                    pctY = Math.round(((btnRect.top + btnRect.height / 2 - contRect.top) / contRect.height) * 100);
                    pctX = Math.max(0, Math.min(100, pctX));
                    pctY = Math.max(0, Math.min(100, pctY));
                }
            }

            copyOverlay.style.setProperty('--origin-x', `${pctX}%`);
            copyOverlay.style.setProperty('--origin-y', `${pctY}%`);

            copyOverlay.classList.remove('fading-out');
            copyOverlay.classList.add('active');

            // Pause story auto-advance during celebration
            isPaused = true;

            // Display for at least 1s full view, then smooth fade-out (~0.26s)
            copyCelebrationTimeout = setTimeout(() => {
                copyOverlay.classList.add('fading-out');
                copyCelebrationTimeout = setTimeout(() => {
                    copyOverlay.classList.remove('active', 'fading-out');
                    copyCelebrationTimeout = null;
                    isPaused = false;
                }, 260);
            }, 1350);
        }

        // Tap on overlay to dismiss early
        if (copyOverlay) {
            copyOverlay.addEventListener('click', (e) => {
                e.stopPropagation();
                if (copyCelebrationTimeout) {
                    clearTimeout(copyCelebrationTimeout);
                    copyOverlay.classList.add('fading-out');
                    copyCelebrationTimeout = setTimeout(() => {
                        copyOverlay.classList.remove('active', 'fading-out');
                        copyCelebrationTimeout = null;
                        isPaused = false;
                    }, 180);
                }
            });
        }

        function copyTextToClipboard(text, targetEl) {
            if (!text) return;

            if (targetEl && targetEl.classList) {
                targetEl.classList.add('copy-pressed');
                setTimeout(() => targetEl.classList.remove('copy-pressed'), 250);
            }

            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(() => {
                    triggerCopyCelebration(targetEl, text);
                }).catch(() => {
                    triggerCopyCelebration(targetEl, text);
                });
            } else {
                try {
                    const tempInput = document.createElement('textarea');
                    tempInput.value = text;
                    tempInput.style.position = 'fixed';
                    tempInput.style.opacity = '0';
                    document.body.appendChild(tempInput);
                    tempInput.select();
                    document.execCommand('copy');
                    document.body.removeChild(tempInput);
                } catch (_) { }
                triggerCopyCelebration(targetEl, text);
            }
        }

        // Copy Alias & Copy Sticker Handlers
        const btnCopyAlias = document.getElementById('btnCopyAlias');
        if (btnCopyAlias) {
            btnCopyAlias.onclick = (e) => {
                e.stopPropagation();
                const aliasEl = document.getElementById('aliasText');
                const alias = aliasEl ? aliasEl.textContent.trim() : 'BODA.CELIA.ALFREDO';
                copyTextToClipboard(alias, btnCopyAlias);
            };
        }

        document.addEventListener('click', (e) => {
            // Anchor links are for navigation (internal slide jumps or external URLs), never copy to clipboard
            if (e.target.closest('a[href]')) return;

            const copyBtn = e.target.closest('.instagram-copy-sticker, button.slide-el-copy, [data-copy-val], .payment-alias-badge');
            if (!copyBtn || copyBtn.tagName === 'A' || copyBtn.closest('a')) return;
            e.stopPropagation();
            e.preventDefault();
            const val = copyBtn.getAttribute('data-copy-val') || copyBtn.querySelector('.location-sticker-text, .payment-alias-text')?.textContent?.trim() || copyBtn.textContent.trim();
            if (val) {
                copyTextToClipboard(val, copyBtn);
            }
        }, true);

        // Internal slide navigation for links starting with '#' (e.g. #3 or #lugar)
        document.addEventListener('click', (e) => {
            const linkEl = e.target.closest('a[href^="#"].slide-el-link, a[href^="#"].instagram-link-sticker');
            if (!linkEl) return;
            const targetHash = linkEl.getAttribute('href');
            if (targetHash && targetHash.length > 1) {
                e.preventDefault();
                e.stopPropagation();
                const rawHash = targetHash.replace(/^#/, '').trim().toLowerCase();
                const foundIdx = slides.findIndex(s => (s.getAttribute('data-slide-id') || '').toLowerCase() === rawHash);
                if (foundIdx !== -1) {
                    goToSlide(foundIdx);
                } else {
                    const num = parseInt(rawHash, 10);
                    if (!isNaN(num) && num >= 1 && num <= slides.length) {
                        goToSlide(num - 1);
                    }
                }
            }
        }, true);

        // Google Calendar Buttons & Stickers
        const containerEl = document.getElementById("storyContainer");
        const inviteUrl = (containerEl && containerEl.dataset.inviteUrl) || window.location.href;
        const detailsText = `Casamiento Celia Muzaber y Alfredo Rezinovsky\n${inviteUrl}`;
        const calUrl = `https://calendar.google.com/calendar/render?action=TEMPLATE&text=Boda+Celia+y+Alfredo&dates=20270319T210000Z/20270320T070000Z&location=Luna+India%3A+Castro+Barros%2C+M5513%2C+Mendoza&details=${encodeURIComponent(detailsText)}`;

        const btnCal = document.getElementById('btnGoogleCalendar');
        if (btnCal) {
            btnCal.href = calUrl;
        }

        const stickerCal = document.getElementById('storyCountdownSticker');
        if (stickerCal) {
            stickerCal.href = calUrl;
        }

        // Live Countdown
        updateCountdown();
        setInterval(updateCountdown, 1000);

        // RSVP Accordion Toggles
        document.querySelectorAll('.rsvp-card-header').forEach(header => {
            header.onclick = (e) => {
                e.preventDefault();
                e.stopPropagation();
                flushAutoSave();
                const card = header.closest('.rsvp-card');
                if (!card) return;
                const isExpanded = card.classList.contains('expanded');
                document.querySelectorAll('.rsvp-card').forEach(c => c.classList.remove('expanded'));
                const payCard = document.querySelector('.rsvp-payment-card');
                if (payCard) payCard.classList.remove('focused-highlight');
                if (!isExpanded) {
                    card.classList.add('expanded');
                    setTimeout(() => {
                        centerElementInForm(card);
                    }, 80);
                }
            };
        });


        // RSVP Form Initial Snapshots
        document.querySelectorAll('[data-guest-id]').forEach(card => {
            const guestId = card.getAttribute('data-guest-id');
            savedGuestStates[guestId] = JSON.stringify(getGuestPayload(card));
        });

        // Dynamic Guest Names Variable Engine ({name})
        const storyContainerEl = document.getElementById('storyContainer');
        const initialCountAttr = storyContainerEl ? storyContainerEl.getAttribute('data-names-count') : null;
        const initialGroupNames = storyContainerEl ? (storyContainerEl.getAttribute('data-group-names') || '') : '';
        const initialCountParsed = initialCountAttr ? parseInt(initialCountAttr, 10) : 0;
        const initialInvNames = storyContainerEl ? (storyContainerEl.getAttribute('data-inv-names') || '') : '';
        const initialResNames = storyContainerEl ? (storyContainerEl.getAttribute('data-res-names') || '') : '';
        const initialInvCountAttr = storyContainerEl ? storyContainerEl.getAttribute('data-inv-count') : null;
        const initialResCountAttr = storyContainerEl ? storyContainerEl.getAttribute('data-res-count') : null;
        const initialInvCount = initialInvCountAttr !== null ? parseInt(initialInvCountAttr, 10) : 0;
        const initialResCount = initialResCountAttr !== null ? parseInt(initialResCountAttr, 10) : 0;

        let lastValidGroupNames = initialGroupNames;
        let lastValidCount = (initialCountParsed && !isNaN(initialCountParsed) && initialCountParsed > 0) ? initialCountParsed : 1;

        function formatGuestNames(namesList) {
            if (!namesList || namesList.length === 0) return '';
            if (namesList.length === 1) return namesList[0];
            if (namesList.length === 2) return `${namesList[0]} y ${namesList[1]}`;
            return `${namesList.slice(0, -1).join(', ')} y ${namesList[namesList.length - 1]}`;
        }

        function updateStoryGuestNames() {
            const guestCards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-card[data-guest-id]'));

            const allGuests = [];
            const invGuests = [];
            const resGuests = [];

            guestCards.forEach(card => {
                const nInput = card.querySelector('input[name^="nombre_"]');
                const aInput = card.querySelector('input[name^="apellido_"]');
                const nombreVal = nInput ? nInput.value.trim() : '';
                const apellidoVal = aInput ? aInput.value.trim() : '';
                const displayName = nombreVal || apellidoVal;

                const nivel = (card.getAttribute('data-nivel') || '').trim().toLowerCase();
                const rawMonto = (card.getAttribute('data-monto') || '').replace(/[^\d]/g, '');
                const monto = parseInt(rawMonto, 10) || 0;
                const isReserva = (nivel === 'reserva' || monto > 0);

                const tipo = (card.getAttribute('data-tipo') || '').trim().toLowerCase();
                const pa = (card.getAttribute('data-pa') || '').trim().toLowerCase();
                const isNino = /niñ|nin/.test(tipo) || /niñ|nin/.test(pa);
                const hasNoLastname = !apellidoVal;
                const isSecondary = Boolean(hasNoLastname || isNino);

                const item = { nombre: displayName, isReserva: isReserva, isSecondary: isSecondary };
                allGuests.push(item);
                if (isReserva) {
                    resGuests.push(item);
                } else {
                    invGuests.push(item);
                }
            });

            // Put guests without lastname or with "menu niño" last (stable sort)
            allGuests.sort((a, b) => (a.isSecondary ? 1 : 0) - (b.isSecondary ? 1 : 0));
            invGuests.sort((a, b) => (a.isSecondary ? 1 : 0) - (b.isSecondary ? 1 : 0));
            resGuests.sort((a, b) => (a.isSecondary ? 1 : 0) - (b.isSecondary ? 1 : 0));

            function formatSubgroup(subgroupList) {
                if (!subgroupList || subgroupList.length === 0) return '';
                const named = subgroupList
                    .map(g => g.nombre)
                    .filter(n => n && n.toLowerCase() !== 'invitado');
                const unnamedCount = subgroupList.length - named.length;
                if (named.length === 0) {
                    return unnamedCount <= 1 ? 'Acompañante' : 'Acompañantes';
                }
                const items = [...named];
                if (unnamedCount === 1) items.push('Acompañante');
                else if (unnamedCount > 1) items.push('Acompañantes');
                return formatGuestNames(items);
            }

            // 1. Guest names ({name}) - for mixta groups, only include invitados
            const isMixta = (invGuests.length > 0 && resGuests.length > 0);
            const targetGuestsForName = isMixta ? invGuests : allGuests;
            const targetNamed = targetGuestsForName.map(g => g.nombre).filter(Boolean);
            let formattedNames = '';
            let count = guestCards.length || lastValidCount || 1;

            if (targetNamed.length > 0) {
                formattedNames = formatGuestNames(targetNamed);
                lastValidGroupNames = formattedNames;
                lastValidCount = count;
            } else if (guestCards.length > 0) {
                formattedNames = lastValidGroupNames || initialGroupNames || 'Familia / Pareja';
                lastValidCount = count;
            } else {
                formattedNames = lastValidGroupNames || initialGroupNames || 'Familia / Pareja';
                count = lastValidCount || 1;
            }

            // 2. Invitados names ({inv}) and count
            let currentInvNames = '';
            let currentInvCount = initialInvCount;
            if (invGuests.length > 0) {
                currentInvNames = formatSubgroup(invGuests);
                currentInvCount = invGuests.length;
            } else if (initialInvNames) {
                currentInvNames = initialInvNames;
            }

            // 3. Reservas names ({res}) and count
            let currentResNames = '';
            let currentResCount = initialResCount;
            if (resGuests.length > 0) {
                currentResNames = formatSubgroup(resGuests);
                currentResCount = resGuests.length;
            } else if (initialResNames) {
                currentResNames = initialResNames;
            }

            // Retrieve price for the first guest in the invitation
            let cardValue = '';
            const container = document.getElementById('storyContainer');
            if (container && container.getAttribute('data-card-value')) {
                cardValue = container.getAttribute('data-card-value');
            }
            if (!cardValue) {
                const firstCard = document.querySelector('.rsvp-guest-card[data-guest-id], .rsvp-card[data-guest-id]');
                if (firstCard) {
                    const rawMonto = firstCard.getAttribute('data-monto') || '';
                    const m = parseCurrencyAmount(rawMonto);
                    if (m > 0) {
                        cardValue = formatCurrency(m);
                    }
                }
            }

            function escapeHtml(text) {
                if (!text) return '';
                return String(text)
                    .replace(/&/g, '&amp;')
                    .replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;')
                    .replace(/"/g, '&quot;')
                    .replace(/'/g, '&#039;');
            }

            function renderSlideTextHtml(text) {
                if (!text) return '';
                const lines = text.split(/\r?\n/);
                const hasPipe = lines.some(l => l.includes('|'));
                if (!hasPipe) return null;

                let html = '<div class="slide-itinerary-grid">';
                lines.forEach(line => {
                    const trimmed = line.trim();
                    if (!trimmed) {
                        html += '<div class="itinerary-spacer"></div>';
                    } else if (line.includes('|')) {
                        const parts = line.split('|');
                        const left = escapeHtml(parts[0].trim());
                        const right = escapeHtml(parts.slice(1).join('|').trim());
                        html += `<div class="itinerary-row"><span class="itinerary-col-time">${left}</span><span class="itinerary-col-event">${right}</span></div>`;
                    } else {
                        html += `<div class="itinerary-full-row">${escapeHtml(trimmed)}</div>`;
                    }
                });
                html += '</div>';
                return html;
            }

            document.querySelectorAll('[data-raw-content]').forEach(el => {
                const raw = el.getAttribute('data-raw-content');
                if (!raw) return;
                const hasNamesVar = /\{(?:name|names|nombre|nombres)\}/i.test(raw);
                const hasInvVar = /\{(?:inv|invitado|invitados)\}/i.test(raw);
                const hasResVar = /\{(?:res|reserva|reservas)\}/i.test(raw);
                const hasValueVar = /\{(?:value|valor|precio|monto)\}/i.test(raw);
                const hasTargetPlur = /\{([a-zA-Z]+):([^|{}]*)\|([^|{}]*)(?:\|([^|{}]*))?\}/.test(raw);
                const hasSingPlur = /\(([^|()]*)\|([^|()]*)\)/.test(raw) || /\{([^|{}]*)\|([^|{}]*)\}/.test(raw);
                if (hasNamesVar || hasInvVar || hasResVar || hasValueVar || hasTargetPlur || hasSingPlur) {
                    let text = raw;
                    if (hasNamesVar) {
                        text = text.replace(/\{(?:name|names|nombre|nombres)\}/gi, () => (formattedNames || ''));
                    }
                    if (hasInvVar) {
                        text = text.replace(/\{(?:inv|invitado|invitados)\}/gi, () => (currentInvNames || ''));
                    }
                    if (hasResVar) {
                        text = text.replace(/\{(?:res|reserva|reservas)\}/gi, () => (currentResNames || ''));
                    }
                    if (hasValueVar) {
                        text = text.replace(/(\$\s*)?\{(?:value|valor|precio|monto)\}/gi, () => (cardValue || ''));
                    }
                    if (hasTargetPlur) {
                        text = text.replace(/\{([a-zA-Z]+):([^|{}]*)\|([^|{}]*)(?:\|([^|{}]*))?\}/g, (match, targetId, sing, plur, zero) => {
                            const tid = targetId.toLowerCase();
                            let c = count;
                            if (tid === 'i' || tid === 'inv' || tid === 'invitado' || tid === 'invitados' || tid === 'invitacion') {
                                c = currentInvCount;
                            } else if (tid === 'r' || tid === 'res' || tid === 'reserva' || tid === 'reservas') {
                                c = currentResCount;
                            }
                            if (c === 0) {
                                return zero !== undefined ? zero : '';
                            }
                            return c === 1 ? sing : plur;
                        });
                    }
                    if (hasSingPlur) {
                        text = text
                            .replace(/\(([^|()]*)\|([^|()]*)\)/g, (match, sing, plur) => (count === 1 ? sing : plur))
                            .replace(/\{([^|{}]*)\|([^|{}]*)\}/g, (match, sing, plur) => (count === 1 ? sing : plur));
                    }
                    const itineraryHtml = renderSlideTextHtml(text);
                    if (itineraryHtml !== null) {
                        el.innerHTML = itineraryHtml;
                    } else {
                        el.textContent = text;
                    }
                }
            });
        }

        // Expandable RSVP Guest Cards (Accordion toggle, 3 status buttons, live name sync)
        const MENU_ICONS = {
            'general': '🍽️',
            'vegetariano': '🥬',
            'vegano': '🌱'
        };

        function triggerCardShockwave(card, duration = 1800) {
            if (!card) return;
            const storyContainer = document.getElementById('storyContainer') || document.body;
            const cRect = card.getBoundingClientRect();
            const sRect = storyContainer.getBoundingClientRect();

            const shockwave = document.createElement('div');
            shockwave.className = 'rsvp-card-shockwave-layer';
            const animSec = (duration / 1000).toFixed(2);
            shockwave.style.cssText = `
                position: absolute;
                top: ${cRect.top - sRect.top}px;
                left: ${cRect.left - sRect.left}px;
                width: ${cRect.width}px;
                height: ${cRect.height}px;
                border-radius: 14px;
                pointer-events: none;
                z-index: 999999 !important;
                animation: floatingCardShockwave ${animSec}s cubic-bezier(0.1, 0.85, 0.25, 1) forwards !important;
            `;
            storyContainer.appendChild(shockwave);

            setTimeout(() => {
                shockwave.remove();
            }, duration);
        }

        let activeAutoAdvanceTimer = null;

        function cancelAutoAdvance() {
            if (activeAutoAdvanceTimer) {
                clearTimeout(activeAutoAdvanceTimer);
                activeAutoAdvanceTimer = null;
            }
        }

        function handleGuestStepAdvancement(currentCard, isAttending) {
            cancelAutoAdvance();

            const allCards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id]'));
            const isCardPending = (c) => {
                const st = c.getAttribute('data-status') || '';
                if (st !== 'si' && st !== 'no') return true;
                if (st === 'si') {
                    const gid = c.getAttribute('data-guest-id');
                    const inpN = c.querySelector(`input[name="nombre_${gid}"]`);
                    const inpA = c.querySelector(`input[name="apellido_${gid}"]`);
                    const n = inpN ? inpN.value.trim() : '';
                    const a = inpA ? inpA.value.trim() : '';
                    const selMenu = c.querySelector('.rsvp-menu-btn.selected');
                    if (!n || !a || !selMenu) return true;
                }
                return false;
            };

            const successBanner = document.getElementById('rsvpSuccessBanner');
            const paymentSection = document.getElementById('rsvpPaymentSection');

            const animationWait = 1000;
            const shockwaveDuration = 1800;

            if (isAttending) {
                const asisteBtn = currentCard.querySelector('.btn-asiste');
                if (asisteBtn) {
                    asisteBtn.classList.remove('confirm-flash');
                    void asisteBtn.offsetWidth;
                    asisteBtn.classList.add('confirm-flash');
                }
                setTimeout(() => {
                    triggerCardShockwave(currentCard);
                }, animationWait);

                setTimeout(() => {
                    currentCard.classList.remove('card-confirm-flash');
                    const btn = currentCard.querySelector('.btn-asiste');
                    if (btn) btn.classList.remove('confirm-flash');
                }, animationWait + shockwaveDuration);
            }

            activeAutoAdvanceTimer = setTimeout(() => {
                activeAutoAdvanceTimer = null;

                const currentIdx = allCards.indexOf(currentCard);
                let nextPending = null;
                if (currentIdx !== -1) {
                    nextPending = allCards.slice(currentIdx + 1).find(isCardPending) ||
                                  allCards.slice(0, currentIdx).find(isCardPending);
                }

                if (nextPending) {
                    if (successBanner) successBanner.style.display = 'none';

                    currentCard.classList.remove('expanded', 'card-confirm-flash');
                    const h = currentCard.querySelector('.rsvp-card-header');
                    if (h) h.setAttribute('aria-expanded', 'false');

                    allCards.forEach(c => {
                        if (c !== nextPending) {
                            c.classList.remove('expanded', 'card-confirm-flash');
                            c.querySelector('.rsvp-card-header')?.setAttribute('aria-expanded', 'false');
                        }
                    });

                    nextPending.classList.add('expanded');
                    nextPending.querySelector('.rsvp-card-header')?.setAttribute('aria-expanded', 'true');
                    setTimeout(() => centerElementInForm(nextPending), 80);
                } else {
                    // All guests have responded!
                    currentCard.classList.remove('expanded', 'card-confirm-flash');
                    const h = currentCard.querySelector('.rsvp-card-header');
                    if (h) h.setAttribute('aria-expanded', 'false');

                    const anyAttending = allCards.some(c => c.getAttribute('data-status') === 'si');
                    if (anyAttending) {
                        if (successBanner) {
                            successBanner.style.display = 'flex';
                            successBanner.classList.remove('banner-flash');
                            void successBanner.offsetWidth; // trigger reflow
                            successBanner.classList.add('banner-flash');
                            triggerCardShockwave(successBanner, 1000);
                        }
                        flushAutoSave();

                        const hasUnpaid = paymentSection &&
                                          paymentSection.style.display !== 'none' &&
                                          !paymentSection.querySelector('.payment-registered-card');

                        if (hasUnpaid) {
                            setTimeout(() => {
                                const payCard = paymentSection.querySelector('.rsvp-payment-card');
                                if (payCard) {
                                    payCard.classList.add('focused-highlight');
                                    centerElementInForm(payCard);
                                }
                            }, 600);
                        } else {
                            setTimeout(() => {
                                centerElementInForm(successBanner || currentCard);
                            }, 120);
                        }
                    }
                }
            }, 5000);
        }

        const guestCards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id]'));
        guestCards.forEach(card => {
            const guestId = card.getAttribute('data-guest-id');
            const header = card.querySelector('.rsvp-card-header');
            const bullet = card.querySelector('.rsvp-bullet');
            const menuIcon = card.querySelector('.rsvp-menu-icon');
            const glutenIcon = card.querySelector('.rsvp-gluten-icon');
            const statusButtons = card.querySelectorAll('.rsvp-status-btn');
            const menuButtons = card.querySelectorAll('.rsvp-menu-btn');
            const celiacCheck = card.querySelector(`input[name="celiaco_${guestId}"]`);
            const inputNombre = card.querySelector(`input[name="nombre_${guestId}"]`);
            const inputApellido = card.querySelector(`input[name="apellido_${guestId}"]`);
            const nameDisplay = card.querySelector('.rsvp-guest-name');

            function updateMenuIconDisplay(status) {
                if (!menuIcon) return;
                if (status === 'no') {
                    menuIcon.textContent = '';
                    return;
                }
                const selBtn = card.querySelector('.rsvp-menu-btn.selected');
                const selMenu = selBtn ? selBtn.getAttribute('data-menu') : '';
                menuIcon.textContent = MENU_ICONS[selMenu] || '';
            }

            function updateGlutenIconDisplay(status) {
                if (!glutenIcon) return;
                const isCeliac = celiacCheck ? celiacCheck.checked : false;
                if (status !== 'no' && isCeliac) {
                    glutenIcon.style.display = 'inline-flex';
                } else {
                    glutenIcon.style.display = 'none';
                }
            }

            // 1. Accordion Toggle on clicking the Header / Row
            if (header) {
                const toggleCard = (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    cancelAutoAdvance();
                    flushAutoSave();
                    const isExpanded = card.classList.contains('expanded');

                    if (isExpanded && isGuestHalfReady(card)) {
                        highlightHalfReadyCard(card);
                        return;
                    }

                    const otherExpandedHalfReady = guestCards.find(c => c !== card && c.classList.contains('expanded') && isGuestHalfReady(c));
                    if (otherExpandedHalfReady) {
                        highlightHalfReadyCard(otherExpandedHalfReady);
                        return;
                    }

                    // Close other cards for clean accordion
                    guestCards.forEach(c => {
                        if (c !== card) {
                            c.classList.remove('expanded');
                            const h = c.querySelector('.rsvp-card-header');
                            if (h) h.setAttribute('aria-expanded', 'false');
                        }
                    });
                    const payCard = document.querySelector('.rsvp-payment-card');
                    if (payCard) {
                        payCard.classList.remove('focused-highlight');
                    }
                    if (isExpanded) {
                        card.classList.remove('expanded');
                        header.setAttribute('aria-expanded', 'false');
                    } else {
                        card.classList.add('expanded');
                        header.setAttribute('aria-expanded', 'true');
                        setTimeout(() => {
                            centerElementInForm(card);
                        }, 80);
                    }
                };

                header.addEventListener('click', toggleCard);
                header.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                        toggleCard(e);
                    }
                });
            }

            function clearCardErrors() {
                if (inputNombre) inputNombre.classList.remove('input-pulse-error', 'input-field-error', 'input-flash-error');
                if (inputApellido) inputApellido.classList.remove('input-pulse-error', 'input-field-error', 'input-flash-error');
                const mBtns = card.querySelectorAll('.rsvp-menu-btn');
                mBtns.forEach(b => b.classList.remove('menu-pulse-error', 'menu-btn-error'));
                const menuBox = card.querySelector('.rsvp-menu-buttons');
                if (menuBox) menuBox.classList.remove('menu-flash-error');
                const cLabel = card.querySelector('.rsvp-celiac-label');
                if (cLabel) cLabel.classList.remove('celiac-pulse-highlight');
                if (card._celiacHighlightTimeout) {
                    clearTimeout(card._celiacHighlightTimeout);
                    card._celiacHighlightTimeout = null;
                }
            }

            function isCardFull() {
                const n = inputNombre ? inputNombre.value.trim() : '';
                const a = inputApellido ? inputApellido.value.trim() : '';
                const selectedMenuBtn = card.querySelector('.rsvp-menu-btn.selected');
                return Boolean(n && a && selectedMenuBtn);
            }

            function checkAndAdvanceIfComplete() {
                const status = card.getAttribute('data-status') || '';
                if (status !== 'si') return false;

                if (isCardFull()) {
                    clearCardErrors();
                    queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                    handleGuestStepAdvancement(card, true);
                    return true;
                }
                return false;
            }

            // 2. Status Buttons Click Handlers ("Asiste", "No asiste", "Pendiente")
            statusButtons.forEach(btn => {
                btn.addEventListener('click', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    cancelAutoAdvance();

                    const val = btn.getAttribute('data-val') || '';

                    // Always set the selected status and styling
                    card.setAttribute('data-status', val);

                    // Update button styling
                    statusButtons.forEach(b => b.classList.remove('selected'));
                    btn.classList.add('selected');

                    // Update Bullet Color
                    if (bullet) {
                        bullet.classList.remove('bullet-si', 'bullet-no', 'bullet-pending');
                        if (val === 'si') {
                            bullet.classList.add('bullet-si');
                        } else if (val === 'no') {
                            bullet.classList.add('bullet-no');
                        } else {
                            bullet.classList.add('bullet-pending');
                        }
                    }

                    // Toggle dietary menu section visibility (disappears only when 'no')
                    const menuSection = card.querySelector('.rsvp-menu-section');
                    if (menuSection) {
                        if (val === 'no') {
                            menuSection.style.display = 'none';
                        } else {
                            menuSection.style.display = 'flex';
                        }
                    }

                    if (val === 'si' && !isCardFull()) {
                        showToast('Completá nombre, apellido y menú para guardar tu confirmación');
                    }

                    updateMenuIconDisplay(val);
                    updateGlutenIconDisplay(val);
                    updateSlideList();
                    updatePaymentSection();

                    // When status is "si": validate required fields
                    if (val === 'si') {
                        const n = inputNombre ? inputNombre.value.trim() : '';
                        const a = inputApellido ? inputApellido.value.trim() : '';
                        const selectedMenuBtn = card.querySelector('.rsvp-menu-btn.selected');
                        const isComplete = Boolean(n && a && selectedMenuBtn);

                        if (!isComplete) {
                            // Expand card to show inputs and menu
                            guestCards.forEach(c => {
                                if (c !== card) {
                                    c.classList.remove('expanded');
                                    const h = c.querySelector('.rsvp-card-header');
                                    if (h) h.setAttribute('aria-expanded', 'false');
                                }
                            });
                            const payCard = document.querySelector('.rsvp-payment-card');
                            if (payCard) {
                                payCard.classList.remove('focused-highlight');
                            }
                            card.classList.add('expanded');
                            if (header) header.setAttribute('aria-expanded', 'true');
                            setTimeout(() => {
                                centerElementInForm(card);
                            }, 80);

                            // Flash missing fields red until user interacts
                            if (!n && inputNombre) inputNombre.classList.add('input-pulse-error');
                            if (!a && inputApellido) inputApellido.classList.add('input-pulse-error');
                            if (!selectedMenuBtn) {
                                const mBtns = card.querySelectorAll('.rsvp-menu-btn');
                                mBtns.forEach(b => b.classList.add('menu-pulse-error'));
                                flashCeliacBox(card);
                            }

                            const emptyInput = (!n) ? inputNombre : ((!a) ? inputApellido : null);
                            if (emptyInput) {
                                emptyInput.focus();
                            }

                            queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                            return;
                        }

                        // If already complete, clear errors and advance!
                        clearCardErrors();
                        queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                        handleGuestStepAdvancement(card, true);
                        return;
                    }

                    // For "no" or "pendiente": clear any flashing errors
                    clearCardErrors();

                    if (checkAllRejected()) {
                        document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-guest-row[data-guest-id], .rsvp-card[data-guest-id]').forEach(c => {
                            const gid = c.getAttribute('data-guest-id');
                            if (gid) dirtyGuests.add(gid);
                        });
                        flushAutoSave();

                        // Automatically jump to the enabled hidden slide (e.g. Gato Triste)
                        const targetIdx = slides.findIndex(s => s.getAttribute('data-hidden') === 'true' || s.getAttribute('data-slide-id') === 'triste');
                        if (targetIdx !== -1) {
                            goToSlide(targetIdx);
                        }
                    } else {
                        queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                        if (val === 'no') {
                            handleGuestStepAdvancement(card, false);
                        } else {
                            const successBanner = document.getElementById('rsvpSuccessBanner');
                            if (successBanner) successBanner.style.display = 'none';
                        }
                    }
                });
            });

            // Menu Buttons ("General", "Vegetariano", "Vegano")
            menuButtons.forEach(mBtn => {
                mBtn.addEventListener('click', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    cancelAutoAdvance();
                    menuButtons.forEach(b => {
                        b.classList.remove('selected', 'menu-btn-error', 'menu-pulse-error');
                    });
                    mBtn.classList.add('selected');
                    const menuBox = card.querySelector('.rsvp-menu-buttons');
                    if (menuBox) menuBox.classList.remove('menu-flash-error');
                    updateMenuIconDisplay(card.getAttribute('data-status'));
                    queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);

                    // If card is marked as "Asiste" and now is full, auto-save and advance!
                    checkAndAdvanceIfComplete();
                });
            });

            // Sin Gluten Checkbox
            if (celiacCheck) {
                celiacCheck.addEventListener('change', () => {
                    cancelAutoAdvance();
                    const cLabel = card.querySelector('.rsvp-celiac-label');
                    if (cLabel) cLabel.classList.remove('celiac-pulse-highlight');
                    if (card._celiacHighlightTimeout) {
                        clearTimeout(card._celiacHighlightTimeout);
                        card._celiacHighlightTimeout = null;
                    }
                    updateGlutenIconDisplay(card.getAttribute('data-status'));
                    queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                });
            }

            if (inputNombre && inputNombre.value.trim()) {
                card.dataset.lastValidNombre = inputNombre.value.trim();
            }

            // 3. Name & Lastname Live Sync
            function syncGuestName() {
                const n = inputNombre ? inputNombre.value.trim() : '';
                const a = inputApellido ? inputApellido.value.trim() : '';
                const full = (n || a) ? `${n} ${a}`.trim() : 'Acompañante';
                if (nameDisplay) {
                    nameDisplay.textContent = full;
                }
                if (n) {
                    card.dataset.lastValidNombre = n;
                }

                updateStoryGuestNames();
                updatePaymentSection();
                queueAutoSave(guestId, AUTOSAVE_CONFIG.INPUT_DEBOUNCE_MS);
            }

            if (inputNombre) {
                inputNombre.addEventListener('input', () => {
                    cancelAutoAdvance();
                    if (inputNombre.value.trim().length > 0) {
                        inputNombre.classList.remove('input-field-error', 'input-flash-error', 'input-pulse-error');
                    }
                    syncGuestName();
                });
                inputNombre.addEventListener('blur', () => {
                    flushAutoSave();
                    checkAndAdvanceIfComplete();
                });
                inputNombre.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        if (inputApellido && !inputApellido.value.trim()) {
                            inputApellido.focus();
                        } else {
                            checkAndAdvanceIfComplete();
                        }
                    }
                });
            }
            if (inputApellido) {
                inputApellido.addEventListener('input', () => {
                    cancelAutoAdvance();
                    if (inputApellido.value.trim().length > 0) {
                        inputApellido.classList.remove('input-field-error', 'input-flash-error', 'input-pulse-error');
                    }
                    syncGuestName();
                });
                inputApellido.addEventListener('blur', () => {
                    flushAutoSave();
                    checkAndAdvanceIfComplete();
                });
                inputApellido.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        checkAndAdvanceIfComplete();
                    }
                });
            }

            // Initial Menu & Gluten Icon State
            updateMenuIconDisplay(card.getAttribute('data-status'));
            updateGlutenIconDisplay(card.getAttribute('data-status'));
        });

        // Initialize story texts with current names
        updateStoryGuestNames();

        // RSVP Form Radio & Input Bindings (Legacy or Detailed)
        const cards = Array.from(document.querySelectorAll('.rsvp-card'));
        cards.forEach((card, cardIdx) => {
            const guestId = card.getAttribute('data-guest-id');
            const badge = card.querySelector('.guest-badge');
            const radios = card.querySelectorAll(`input[name="asistencia_${guestId}"]`);
            const dietSection = card.querySelector('.diet-section');
            const menuRadios = card.querySelectorAll(`input[name="menu_${guestId}"]`);
            const celiacCheck = card.querySelector(`input[name="celiaco_${guestId}"]`);

            radios.forEach(radio => {
                radio.onchange = () => {
                    card.querySelectorAll('.radio-label').forEach(lbl => {
                        lbl.classList.remove('selected-si', 'selected-no', 'selected-pending');
                    });
                    const parentLabel = radio.closest('.radio-label');
                    if (radio.value === 'si') {
                        parentLabel?.classList.add('selected-si');
                        if (dietSection) dietSection.style.display = 'block';
                        if (badge) {
                            badge.className = 'guest-badge badge-si';
                            badge.textContent = '✓ Asiste';
                        }
                    } else if (radio.value === 'no') {
                        parentLabel?.classList.add('selected-no');
                        if (dietSection) dietSection.style.display = 'none';
                        if (badge) {
                            badge.className = 'guest-badge badge-no';
                            badge.textContent = '✗ No asiste';
                        }
                    } else {
                        parentLabel?.classList.add('selected-pending');
                        if (dietSection) dietSection.style.display = 'block';
                        if (badge) {
                            badge.className = 'guest-badge badge-pending';
                            badge.textContent = '⏳ Pendiente';
                        }
                    }

                    card.setAttribute('data-status', radio.value);
                    updateDietIcons(card);
                    updateSlideList();
                    updatePaymentSection();

                    if (checkAllRejected()) {
                        document.querySelectorAll('.rsvp-guest-card[data-guest-id], .rsvp-guest-row[data-guest-id], .rsvp-card[data-guest-id]').forEach(c => {
                            const gid = c.getAttribute('data-guest-id');
                            if (gid) dirtyGuests.add(gid);
                        });
                        flushAutoSave();

                        const targetIdx = slides.findIndex(s => s.getAttribute('data-hidden') === 'true' || s.getAttribute('data-slide-id') === 'triste');
                        if (targetIdx !== -1) {
                            goToSlide(targetIdx);
                        }
                    } else {
                        queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                        if (radio.value === 'si') {
                            handleGuestStepAdvancement(card, true);
                        } else if (radio.value === 'no') {
                            handleGuestStepAdvancement(card, false);
                        } else {
                            const successBanner = document.getElementById('rsvpSuccessBanner');
                            if (successBanner) successBanner.style.display = 'none';
                        }
                    }
                };
            });

            menuRadios.forEach(mRadio => {
                mRadio.onchange = () => {
                    card.querySelectorAll('.menu-radio-label').forEach(lbl => lbl.classList.remove('selected'));
                    mRadio.closest('.menu-radio-label')?.classList.add('selected');
                    updateDietIcons(card);
                    queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                };
            });

            if (celiacCheck) {
                celiacCheck.onchange = () => {
                    const lbl = celiacCheck.closest('.celiac-checkbox-label');
                    if (celiacCheck.checked) {
                        lbl?.classList.add('selected');
                    } else {
                        lbl?.classList.remove('selected');
                    }
                    updateDietIcons(card);
                    queueAutoSave(guestId, AUTOSAVE_CONFIG.CLICK_DEBOUNCE_MS);
                };
            }

            const inputNombre = card.querySelector(`input[name="nombre_${guestId}"]`);
            const inputApellido = card.querySelector(`input[name="apellido_${guestId}"]`);
            const headerName = card.querySelector('.guest-header-name');
            const chipName = document.querySelector(`[data-chip-guest-id="${guestId}"] .chip-name-text`);

            function syncName() {
                const n = inputNombre ? inputNombre.value.trim() : '';
                const a = inputApellido ? inputApellido.value.trim() : '';
                const full = (n || a) ? `${n} ${a}`.trim() : 'Acompañante';
                if (headerName) headerName.textContent = full;
                if (chipName) chipName.textContent = full;
                updatePaymentSection();
                queueAutoSave(guestId, AUTOSAVE_CONFIG.INPUT_DEBOUNCE_MS);
            }

            if (inputNombre) {
                inputNombre.addEventListener('input', syncName);
                inputNombre.addEventListener('blur', () => flushAutoSave());
            }
            if (inputApellido) {
                inputApellido.addEventListener('input', syncName);
                inputApellido.addEventListener('blur', () => flushAutoSave());
            }
        });

        initComprobanteUploader();

        const paymentCardEl = document.querySelector('.rsvp-payment-card');
        if (paymentCardEl) {
            paymentCardEl.addEventListener('click', () => {
                paymentCardEl.classList.add('focused-highlight');
                guestCards.forEach(c => {
                    c.classList.remove('expanded');
                    const h = c.querySelector('.rsvp-card-header');
                    if (h) h.setAttribute('aria-expanded', 'false');
                });
                centerElementInForm(paymentCardEl);
            });
        }

        updatePaymentSection();
        initRsvpScrollHint();
        isRsvpInitialized = true;
    }

    // Immediate save on clicking or tapping outside the RSVP form
    function handleOutsideFormClick(e) {
        const form = document.getElementById('storyRsvpForm');
        if (!form) return;
        if (!form.contains(e.target)) {
            flushAutoSave().then(() => {
                flushGoogleSheetsCache();
            });
        }
    }
    document.addEventListener('pointerdown', handleOutsideFormClick, { passive: true });
    document.addEventListener('click', handleOutsideFormClick, { passive: true });

    // Page exit listeners
    window.addEventListener('beforeunload', (e) => {
        handleFormSlideExit();
        const cards = Array.from(document.querySelectorAll('.rsvp-guest-card[data-guest-id]'));
        if (cards.some(isGuestHalfReady)) {
            e.preventDefault();
            e.returnValue = '';
            return '';
        }
    });
    window.addEventListener('pagehide', handleFormSlideExit);
    window.addEventListener('pageshow', (event) => {
        if (event.persisted) {
            const url = new URL(window.location.href);
            url.searchParams.set('_t', Date.now());
            window.location.replace(url.toString());
        }
    });
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {
            handleFormSlideExit();
            releaseWakeLock();
        } else if (document.visibilityState === 'visible') {
            if (!isPaused) {
                requestWakeLock();
            }
            if (isDesktop) {
                const desktopVid = document.getElementById('desktopBgVideo');
                if (desktopVid) {
                    desktopVid.play().catch(() => {});
                }
            }
        }
    });
    window.addEventListener('pagehide', releaseWakeLock);
    document.addEventListener('pointerdown', () => {
        if (!isPaused && (!wakeLockSentinel || wakeLockSentinel.released)) {
            requestWakeLock();
        }
    }, { passive: true });

    // ==============================================================
    // 📥 Critical Media Preloader & Lookahead Buffering
    // ==============================================================
    let isBuffering = false;

    function preloadInitialSlide(targetIdx) {
        const slide = slides[targetIdx] || slides[0];
        const preloader = document.getElementById('storyPreloader');

        let failsafeTimer = null;
        let isFinished = false;
        function finish() {
            if (isFinished) return;
            isFinished = true;
            if (failsafeTimer) clearTimeout(failsafeTimer);

            if (preloader) {
                preloader.classList.add('hidden');
                setTimeout(() => {
                    preloader.style.display = 'none';
                }, 420);
            }

            const curSlide = slides[currentIndex];
            const video = curSlide ? curSlide.querySelector('video') : null;
            if (video) {
                video.currentTime = 0;
                video.play().catch(() => { });
            }

            startSlideTimer();
            requestWakeLock();
            preloadNextSlide(currentIndex + 1);
        }

        failsafeTimer = setTimeout(() => {
            finish();
        }, 3000);

        if (!slide) {
            finish();
            return;
        }

        const video = slide.querySelector('video');
        const img = slide.querySelector('img.story-bg-image');

        if (video) {
            video.preload = 'auto';
            if (video.readyState >= 3) {
                finish();
                return;
            }
            const onReady = () => {
                video.removeEventListener('canplaythrough', onReady);
                video.removeEventListener('loadeddata', onReady);
                finish();
            };
            video.addEventListener('canplaythrough', onReady, { once: true });
            video.addEventListener('loadeddata', onReady, { once: true });
            if (video.readyState === 0) {
                video.load();
            }
        } else if (img) {
            if (img.complete && img.naturalWidth > 0) {
                finish();
                return;
            }
            img.onload = finish;
            img.onerror = finish;
        } else {
            finish();
        }
    }

    function preloadNextSlide(nextIdx) {
        if (nextIdx < 0 || nextIdx >= slides.length) return;
        const nextSlide = slides[nextIdx];
        if (!nextSlide) return;

        const nextVideo = nextSlide.querySelector('video');
        if (nextVideo) {
            nextVideo.preload = 'auto';
            if (nextVideo.readyState === 0) {
                nextVideo.load();
            }
        }

        const nextImg = nextSlide.querySelector('img.story-bg-image');
        if (nextImg && nextImg.src && !nextImg.complete) {
            const tempImg = new Image();
            tempImg.src = nextImg.src;
        }
    }

    // ==============================================================
    // 🚀 Instant Initialization (SSR) + Background Real-Time Sync
    // ==============================================================
    function initStory() {
        try {
            updateStoryScale();
            const slidesContainer = document.getElementById('storySlides');

            if (!slidesContainer) return;

            updateSlideList();
            if (slides.length === 0) return;

            buildProgressBars();
            bindInteractiveEvents();

            const targetIdx = getTargetIndexFromHash();
            currentIndex = targetIdx;
            elapsedTimeOnSlide = 0;
            updateUrlHash(currentIndex);
            showSlide(currentIndex);
            preloadInitialSlide(targetIdx);
        } catch (err) {
            console.error('Error during initStory:', err);
            const preloader = document.getElementById('storyPreloader');
            if (preloader) {
                preloader.classList.add('hidden');
                setTimeout(() => {
                    preloader.style.display = 'none';
                }, 420);
            }
        }
    }

    // Launch instant initialization
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initStory);
    } else {
        initStory();
    }

})();
