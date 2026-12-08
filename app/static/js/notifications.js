(() => {
    const bell = document.querySelector('.notif-bell[data-count-url]');
    if (!bell) return;

    let pending = false;
    let stopped = false;

    async function refreshNotifications() {
        if (document.hidden || pending || stopped) return;
        pending = true;
        try {
            const response = await fetch(bell.dataset.countUrl, {
                credentials: 'same-origin',
                cache: 'no-store',
                headers: {'Accept': 'application/json'},
            });
            if (response.redirected || response.status === 401 || response.status === 403) {
                stopped = true;
                clearInterval(timer);
                return;
            }
            if (!response.ok) return;

            const {unread_count: count} = await response.json();
            if (!Number.isSafeInteger(count) || count < 0) return;

            let badge = bell.querySelector('.notif-badge');
            if (count === 0) {
                badge?.remove();
            } else {
                if (!badge) {
                    badge = document.createElement('span');
                    badge.className = 'notif-badge';
                    bell.appendChild(badge);
                }
                badge.textContent = String(count);
            }
            const label = count ? `Уведомления: ${count} непрочитанных` : 'Уведомления';
            bell.title = label;
            bell.setAttribute('aria-label', label);
        } catch {
            // При временной ошибке сети повторяем проверку в следующем цикле.
        } finally {
            pending = false;
        }
    }

    const timer = setInterval(refreshNotifications, 5000);
    document.addEventListener('visibilitychange', refreshNotifications);
    window.addEventListener('focus', refreshNotifications);
    refreshNotifications();
})();
