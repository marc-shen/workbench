;;; test-emacs-helix-minibuffer.el --- Minibuffer integration -*- lexical-binding: t; -*-
;; Run in a separate terminal Emacs, since batch mode reads stdin directly:
;; emacs -Q -nw -l tests/test-emacs-helix-minibuffer.el \
;;   --eval '(kill-emacs (if (zerop (ert-stats-completed-unexpected
;;     (ert-run-tests-batch))) 0 1))'
(require 'ert)
(require 'package)
(require 'use-package)
(setq package-user-dir
      (expand-file-name "../config/emacs/elpa"
                        (file-name-directory load-file-name)))
(package-initialize)
(require 'helix)
(load (expand-file-name "../config/emacs/lisp/init-helix.el"
                        (file-name-directory load-file-name)) nil t)

(defun test-helix-minibuffer-read (reader expected text &optional cancel)
  "Call READER, check EXPECTED Helix state, then submit TEXT or CANCEL."
  (let (seen minibuffer)
    (let ((hook (lambda ()
                  (setq seen t minibuffer (current-buffer))
                  (should (eq (and helix-insert-mode t) expected))
                  (should-not helix-normal-mode)
                  (when expected
                    ;; Exercise the real transition and insert bindings.
                    (helix-insert-exit)
                    (should helix-normal-mode)
                    (helix-insert-mode 1)
                    (let ((last-command-event ?j)) (my-helix-jk-j))
                    (let ((last-command-event ?k)) (my-helix-jk-k))
                    (should (equal (minibuffer-contents) "jk"))
                    (should-not my-helix-jk--timer)
                    (delete-minibuffer-contents))
                  (unless cancel (insert text))
                  ;; Exit after setup, once the recursive command loop exists.
                  (use-local-map (copy-keymap (current-local-map)))
                  (local-set-key [test-helix-finish]
                                 (lambda ()
                                   (interactive)
                                   (if cancel (abort-recursive-edit)
                                     (exit-minibuffer))))
                  (setq unread-command-events '(test-helix-finish)))))
      (unwind-protect
          (progn
            (add-hook 'minibuffer-setup-hook hook 99)
            (if cancel
                (condition-case nil
                    (progn (funcall reader) (ert-fail "Expected quit"))
                  (quit nil))
              (funcall reader)))
        (remove-hook 'minibuffer-setup-hook hook)))
    (should seen)
    (with-current-buffer minibuffer
      (should-not my-helix-minibuffer--active)
      (should-not helix-insert-mode)
      (should-not helix-normal-mode))
    (should-not my-helix-minibuffer-inhibit)))

(ert-deftest helix-minibuffer-plain-and-completion-input ()
  (test-helix-minibuffer-read (lambda () (read-string "Text: ")) t "hello")
  (test-helix-minibuffer-read
   (lambda () (completing-read "Choice: " '("hello" "world"))) t "hello"))

(ert-deftest helix-minibuffer-password-keeps-native-input ()
  (test-helix-minibuffer-read (lambda () (read-passwd "Password: ")) nil "dummy"))

(ert-deftest helix-minibuffer-confirmations-keep-native-input ()
  (let ((use-short-answers nil) (use-dialog-box nil)
        (y-or-n-p-use-read-key nil) (read-char-choice-use-read-key nil))
    (test-helix-minibuffer-read (lambda () (yes-or-no-p "Confirm? ")) nil "yes")
    (test-helix-minibuffer-read (lambda () (y-or-n-p "Confirm? ")) nil "y")
    (test-helix-minibuffer-read (lambda () (read-char-choice "Choice: " '(?y ?n))) nil "y")))

(ert-deftest helix-minibuffer-cancel-does-not-leak-state ()
  (test-helix-minibuffer-read (lambda () (read-string "Cancel: ")) t "" t)
  (test-helix-minibuffer-read (lambda () (read-passwd "Cancel password: ")) nil "" t)
  (test-helix-minibuffer-read (lambda () (read-string "Again: ")) t "hello"))

(ert-deftest helix-minibuffer-respects-global-disable ()
  (let ((helix-global-mode nil))
    (test-helix-minibuffer-read (lambda () (read-string "Text: ")) nil "hello")))
