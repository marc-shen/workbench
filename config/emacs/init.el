;;; init.el --- Main Emacs configuration -*- lexical-binding: t; -*-

;; ~/.emacs.d points to this checkout's config/emacs directory.
;; Local links keep packages and runtime data under ~/Software/data/emacs.
(defconst init-config-directory
  (file-name-directory (or load-file-name buffer-file-name)))

(add-to-list 'load-path (expand-file-name "lisp" init-config-directory))

(setq custom-file (expand-file-name "custom.el" user-emacs-directory))
(load custom-file 'noerror 'nomessage)

;; Package autoloads can run during `package-initialize', before `init-git'.
;; Prevent Magit from claiming C-x g/C-x M-g/C-c M-g at that early stage;
;; our Git commands live together under C-c g instead.
(setq magit-define-global-key-bindings nil)

(require 'init-treesit)
(require 'init-proxy)
(require 'init-package)
(require 'init-tramp)

;; A brand-new machine has to reach `my-install-packages' before configurations
;; that eagerly load third-party packages.  Once installation finishes, a
;; restart loads the complete setup.  Optional packages remain independently
;; guarded by their own `use-package' declarations.
(let ((missing (my-missing-core-packages)))
  (if missing
      (message "Core packages missing (%s); run M-x my-install-packages, then restart Emacs"
               (mapconcat #'symbol-name missing ", "))
    (require 'init-base)
    (require 'init-ui)
    (require 'init-theme)
    (require 'init-keymap)
    (require 'init-completion)
    (require 'init-ask)
    (require 'init-project)
    (require 'init-terminal)
    (require 'init-agent)
    (require 'init-development)
    ;; After init-development so `multiple-cursors' is on the load path when
    ;; helix-mode probes for its integrations.
    (require 'init-helix)
    ;; macOS only: foreground-guarded input source changes follow Helix state.
    (when (eq system-type 'darwin)
      (require 'init-input-source))
    (require 'init-python)
    (require 'init-marimo)
    (require 'init-c)
    (require 'init-fortran)
    (require 'init-latex)
    (require 'init-markdown)
    (require 'init-pdf)
    (require 'init-browser)
    (require 'init-org)
    (require 'init-git)))

;; Restore normal garbage-collection settings after startup.
(setq gc-cons-threshold (* 64 1024 1024)
      gc-cons-percentage 0.1)

(provide 'init)

;;; init.el ends here
