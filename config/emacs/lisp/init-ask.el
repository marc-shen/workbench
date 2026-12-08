;;; init-ask.el --- Local natural-language command search -*- lexical-binding: t; -*-

;; Install through `my-install-packages', then prepare local Ollama and run
;; `emacs-ask-index' after loading the modes whose commands you want to find.
;; The VC checkout preserves lisp/ beside the Python backend at its root.
(use-package emacs-ask
  :if (package-installed-p 'emacs-ask)
  :commands (emacs-ask-index emacs-ask-rebuild-index emacs-ask-cancel-index
             emacs-ask-index-log emacs-ask-status emacs-ask-help
             emacs-ask-execute emacs-ask-translate)
  :bind ("C-c h" . emacs-ask)
  :init
  ;; Keep the SQLite index and exports with the other local runtime data.
  (setq emacs-ask-data-directory
        (expand-file-name "var/emacs-ask/" user-emacs-directory)))

(provide 'init-ask)
;;; init-ask.el ends here
