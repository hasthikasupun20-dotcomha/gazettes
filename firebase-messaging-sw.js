// Service worker for background push notifications (Firebase Cloud Messaging).
importScripts("https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/10.14.1/firebase-messaging-compat.js");

firebase.initializeApp({
  apiKey: "AIzaSyDIF6emyQK1kXxY-Vdd0mjL-RZf8_ytaXY",
  authDomain: "gazettes-app.firebaseapp.com",
  projectId: "gazettes-app",
  storageBucket: "gazettes-app.firebasestorage.app",
  messagingSenderId: "36665521420",
  appId: "1:36665521420:web:48c9cb4076d89c340f8529"
});

// Messages that carry a "notification" payload are shown by the browser itself;
// tapping one opens the link set by the sender (the app).
firebase.messaging();
