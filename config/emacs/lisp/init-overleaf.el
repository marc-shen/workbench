;;; init-overleaf.el --- Optional Overleaf editing -*- lexical-binding: t; -*-

(defvar init-overleaf-cookie-file
  (expand-file-name "var/overleaf/session-cookies.el" user-emacs-directory)
  "Private session-cookie file outside the versioned configuration.
Delete this file to forget the retained Overleaf login.")

(defun init-overleaf-save-cookies (cookies)
  "Save COOKIES in the private runtime directory requested by the user."
  (let ((directory (file-name-directory init-overleaf-cookie-file)))
    (make-directory directory t)
    (set-file-modes directory #o700)
    (let ((temporary (make-temp-file (expand-file-name ".cookies-" directory))))
      (unwind-protect
          (progn
            (write-region cookies nil temporary nil 'silent)
            (rename-file temporary init-overleaf-cookie-file t))
        (when (file-exists-p temporary) (delete-file temporary))))))

(defun init-overleaf-find-file ()
  "Choose an Overleaf document in a new tab with a single LaTeX window.
The upstream command replaces the current buffer's text after connecting;
use a fresh buffer and preserve the original tab's window layout."
  (interactive)
  (require 'overleaf)
  (require 'tab-bar)
  (let ((tab-bar-new-tab-choice
         (buffer-name (generate-new-buffer "*Overleaf*"))))
    (tab-bar-new-tab))
  (if (fboundp 'LaTeX-mode) (LaTeX-mode) (latex-mode))
  (call-interactively #'overleaf-find-file))

(use-package overleaf
  :if (package-installed-p 'overleaf)
  :commands (overleaf-login overleaf-login-via-browser overleaf-find-file
             overleaf-connect overleaf-disconnect overleaf-toggle-track-changes
             overleaf-toggle-auto-save overleaf-browse-project
             overleaf-goto-cursor overleaf-list-users)
  :init
  ;; Upstream's command map is a variable, not an autoloadable keymap function.
  (defvar init-overleaf-command-map
    (let ((map (make-sparse-keymap)))
      (dolist (binding '(("c" . overleaf-connect) ("d" . overleaf-disconnect)
                         ("f" . init-overleaf-find-file) ("b" . overleaf-browse-project)
                         ("t" . overleaf-toggle-track-changes)
                         ("s" . overleaf-toggle-auto-save)
                         ("g" . overleaf-goto-cursor) ("l" . overleaf-list-users)))
        (keymap-set map (car binding) (cdr binding)))
      map))
  (keymap-set global-map "C-c l" init-overleaf-command-map)
  :config
  ;; A function returning nil also permits the pinned browser-login command
  ;; to work before the first login, when no cookie file exists yet.
  (unless overleaf-cookies
    (setq overleaf-cookies
          (lambda ()
            (when (file-readable-p init-overleaf-cookie-file)
              (funcall (overleaf-read-cookies-from-file init-overleaf-cookie-file))))))
  (setq overleaf-save-cookies #'init-overleaf-save-cookies))

(provide 'init-overleaf)
;;; init-overleaf.el ends here
