;;; init-browser.el --- Open links in the system browser -*- lexical-binding: t; -*-

(require 'browse-url)
(require 'goto-addr)

(setq browse-url-browser-function #'browse-url-default-browser)
(global-goto-address-mode 1)

(provide 'init-browser)

;;; init-browser.el ends here
